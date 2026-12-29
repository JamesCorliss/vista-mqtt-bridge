"""Vista MQTT bridge v0.6.1. Full v0.3 status monitoring + HA Alarm REMOTE_CODE keypad + Compass COM port release."""
import argparse, ast, json, logging, re, time, threading
from collections import deque
from pathlib import Path
from logging.handlers import RotatingFileHandler
from datetime import datetime

ROOT = Path(__file__).resolve().parent
COMMAND_MAX_AGE = 5  # seconds; an arm/disarm request older than this is dropped, never sent late


def validate(raw):
    if not re.fullmatch(rb'[0-9A-F]{2}[A-Za-z]{2}[ -~]*00[0-9A-F]{2}', raw):
        raise ValueError('invalid framing')
    if int(raw[:2], 16) != len(raw) or (-sum(raw[:-2]) & 255) != int(raw[-2:], 16):
        raise ValueError('length/checksum mismatch')
    return raw[2:4], raw[4:-4]


def build_frame(payload: str) -> bytes:
    """
    Takes the inner command body without length, checksum, or CRLF
    (e.g., 'zs00' -> b'08zs004B\r\n', 'as00' -> b'08as0064\r\n', 'ah02123400' -> b'0Eah0212340033\r\n').
    """
    body = payload.strip().encode('ascii')
    total_len = len(body) + 4  # +2 hex chars for length, +2 hex chars for checksum
    prefix = f'{total_len:02X}'.encode('ascii') + body
    csum = (-sum(prefix)) & 0xFF
    return prefix + f'{csum:02X}\r\n'.encode('ascii')


def decode(raw):
    kind, data = validate(raw)
    if kind != b'nq' or len(data) != 19 or data[:2] not in (b'F5', b'F6') or not data[2:5].isdigit():
        raise ValueError('unsupported event')
    return int(data[2:5]), 'ON' if data[:2] == b'F5' else 'OFF'


def arming(code):
    return {
        "D": ("Disarmed", "ON", "disarmed"),
        "N": ("Disarmed", "OFF", "disarmed"),
        "H": ("Armed Stay", "None", "armed_home"),
        "A": ("Armed Away", "None", "armed_away"),
    }.get(code, ("Unknown (" + code + ")", "None", "None"))


def snapshot(raw):
    kind, data = validate(raw)
    if kind != b'ZS' or len(data) != 65 or data[:1] != b'1':
        return None
    return {str(i): int(chr(v), 16) for i, v in enumerate(data[1:], 1)}


class Framer:
    def __init__(self):
        self.buf = bytearray()

    def feed(self, data):
        self.buf.extend(data)
        while b'\n' in self.buf:
            line, _, rest = self.buf.partition(b'\n')
            self.buf = bytearray(rest)
            yield bytes(line).rstrip(b'\r')
        if len(self.buf) > 4096:
            logging.warning('Discarding oversized partial frame')
            self.buf.clear()


def replay(path):
    from collections import Counter
    f = Framer()
    counts = Counter()
    bad = 0
    for line in Path(path).read_text(encoding='utf-8-sig').splitlines():
        if ' ASCII: ' not in line:
            continue
        for raw in f.feed(ast.literal_eval(line.split(' ASCII: ', 1)[1])):
            try:
                counts[decode(raw)] += 1
            except ValueError:
                bad += 1
    print('Valid:', sum(counts.values()), 'Rejected:', bad, 'Partial bytes:', len(f.buf))
    for z in sorted({z for z, s in counts}):
        print(f'Zone {z:03}: {counts[z, "ON"]} faults, {counts[z, "OFF"]} restores')


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--replay')
    a = p.parse_args()
    if a.replay:
        replay(a.replay)
        return

    import serial
    import paho.mqtt.client as mqtt

    c = json.loads((ROOT / 'config.json').read_text())
    zones = json.loads((ROOT / 'zones.json').read_text())
    users = json.loads((ROOT / "users.json").read_text(encoding="utf-8-sig")) if (ROOT / "users.json").exists() else {}

    base = c['topic_prefix']
    discovery = c['discovery_prefix']

    # User ID only in config.json (no 4-digit PIN stored on disk). Defaults to "02".
    user_id = str(c.get("user_id", "02")).strip().zfill(2)
    if not re.fullmatch(r'\d{2}', user_id):
        raise SystemExit('Invalid user_id in config.json: must be a 2-digit number like "02".')

    # Map Home Assistant action payloads to Vista-128BPT 2-letter command verbs
    ACTION_VERBS = {
        "ARM_AWAY": "aa",
        "ARM_HOME": "ah",
        "DISARM": "ad",
    }

    states = {}
    attrs = {}
    lock = threading.RLock()
    tx_queue = deque()

    serial_open = False
    healthy = False
    compass_release = False
    panel = "Unknown"
    ha_alarm_state = "None"  # HA shows "None" as unknown; never assume disarmed
    ready = "None"

    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s %(levelname)s %(message)s',
        handlers=[
            logging.StreamHandler(),
            RotatingFileHandler(ROOT / 'vista_bridge.log', maxBytes=5_000_000, backupCount=3, encoding='utf-8')
        ]
    )

    if c['mqtt_host'] == 'HA_IP_ADDRESS':
        raise SystemExit('Edit config.json with your HA MQTT host first.')

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=base + '-bridge')
    if c['mqtt_username']:
        client.username_pw_set(c['mqtt_username'], c['mqtt_password'])
    client.will_set(base + '/availability', 'offline', qos=1, retain=True)

    device_info = {
        'identifiers': [base],
        'name': 'Vista Local',
        'manufacturer': 'Honeywell',
        'model': 'Vista-128BPT'
    }

    def drop_queued(why):
        # Call with lock held.
        if tx_queue:
            logging.warning('Dropped %d unsent alarm command(s): %s', len(tx_queue), why)
            tx_queue.clear()

    def pub(topic, value, retain=True):
        client.publish(topic, value, qos=1, retain=retain)

    def sync():
        pub(base + '/availability', 'offline')

        # 1. Zone Binary Sensors (v0.3)
        for z, info in zones.items():
            uid = f'{base}_zone_{int(z):03}'
            topic = f'{base}/zone/{z}'
            pub(f'{discovery}/binary_sensor/{uid}/config', json.dumps({
                'name': info['name'],
                'unique_id': uid,
                'default_entity_id': 'binary_sensor.' + uid,
                'state_topic': topic,
                'payload_on': 'ON',
                'payload_off': 'OFF',
                'availability_topic': base + '/availability',
                'device_class': info['device_class'],
                'json_attributes_topic': topic + '/attributes',
                'device': device_info
            }))
            pub(topic, states.get(z, 'None'))
            pub(topic + '/attributes', json.dumps(attrs.get(z, {})))

        # 2. Panel Text Status Sensor (v0.3)
        pub(f'{discovery}/sensor/{base}_panel_status/config', json.dumps({
            'name': 'Panel Status',
            'unique_id': base + '_panel_status',
            'state_topic': base + '/panel_status',
            'availability_topic': base + '/availability',
            'device': device_info
        }))
        pub(base + '/panel_status', panel)

        # 3. Home Assistant Alarm Control Panel with REMOTE_CODE numeric keypad (v0.6)
        pub(f'{discovery}/alarm_control_panel/{base}_alarm/config', json.dumps({
            'name': 'Vista Alarm Panel',
            'unique_id': base + '_alarm',
            'state_topic': base + '/alarm/state',
            'command_topic': base + '/alarm/set',
            'command_template': '{"action": "{{ action }}", "code": "{{ code }}"}',
            'availability_topic': base + '/availability',
            'code': 'REMOTE_CODE',
            'code_arm_required': True,
            'code_disarm_required': True,
            'supported_features': ['arm_home', 'arm_away'],
            'device': device_info
        }))
        pub(base + '/alarm/state', ha_alarm_state)

        # 4. Compass COM Port Release Switch (v0.4)
        pub(f'{discovery}/switch/{base}_compass_release/config', json.dumps({
            'name': 'Release COM Port for Compass',
            'unique_id': base + '_compass_release',
            'state_topic': base + '/compass_release/state',
            'command_topic': base + '/compass_release/set',
            'payload_on': 'ON',
            'payload_off': 'OFF',
            'icon': 'mdi:serial-port',
            'device': device_info
        }))
        pub(base + '/compass_release/state', 'ON' if compass_release else 'OFF')

        # 5. Panel Ready & Connectivity Binary Sensors (v0.3)
        for suffix, name, device_class in [
            ('panel_ready', 'Panel Ready', None),
            ('panel_communication', 'Panel Communication', 'connectivity')
        ]:
            uid = base + '_' + suffix
            cfg = {
                'name': name,
                'unique_id': uid,
                'state_topic': base + '/' + suffix,
                'payload_on': 'ON',
                'payload_off': 'OFF',
                'device': device_info
            }
            if device_class:
                cfg.update(
                    device_class=device_class,
                    state_topic=base + '/availability',
                    payload_on='online',
                    payload_off='offline'
                )
            else:
                cfg['availability_topic'] = base + '/availability'
            pub(f'{discovery}/binary_sensor/{uid}/config', json.dumps(cfg))

        pub(base + '/panel_ready', ready)
        pub(base + '/availability', 'online' if (serial_open and healthy and not compass_release) else 'offline')

    def connected(cl, ud, flags, reason, properties):
        if reason.is_failure:
            logging.error('MQTT refused: %s', reason)
            return
        cl.subscribe(base + '/alarm/set', qos=1)
        cl.subscribe(base + '/compass_release/set', qos=1)
        with lock:
            sync()
        logging.info('MQTT connected; %d zone entities + REMOTE_CODE keypad alarm panel announced (user_id=%s)', len(zones), user_id)

    def on_message(cl, ud, msg):
        nonlocal compass_release
        topic = msg.topic
        raw_payload = msg.payload.decode('utf-8', errors='ignore').strip()

        with lock:
            if topic == base + '/compass_release/set':
                cmd = raw_payload.upper()
                if cmd == 'ON':
                    compass_release = True
                    tx_queue.clear()
                    logging.info('Compass mode ON: releasing %s', c['serial_port'])
                elif cmd == 'OFF':
                    compass_release = False
                    logging.info('Compass mode OFF: resuming %s', c['serial_port'])
                pub(base + '/compass_release/state', 'ON' if compass_release else 'OFF')

            elif topic == base + '/alarm/set':
                if msg.retain:
                    logging.warning('Ignored retained alarm command; clear the retained message on %s', topic)
                    return

                if compass_release:
                    logging.warning('Ignored alarm command while COM port is released for Compass')
                    return

                if not (serial_open and healthy):
                    logging.warning('Rejected alarm command: panel communication is down')
                    return

                try:
                    data = json.loads(raw_payload)
                    action = str(data.get('action', '')).strip().upper()
                    pin = str(data.get('code', '')).strip()
                except (json.JSONDecodeError, AttributeError):
                    logging.warning('Invalid alarm payload format (expected JSON with action and code)')
                    return

                if action not in ACTION_VERBS:
                    logging.warning('Unsupported alarm action: %s', action)
                    return

                if not re.fullmatch(r'\d{4}', pin):
                    logging.warning('Rejected %s: valid 4-digit PIN is required', action)
                    return

                # Build frame: <verb><2-digit user_id><4-digit pin>00 -> e.g. ah02123400
                frame = build_frame(f"{ACTION_VERBS[action]}{user_id}{pin}00")
                tx_queue.append((action, frame, time.monotonic()))
                # Never log the PIN or raw frame
                logging.info('Queued panel command: %s (user %s)', action, user_id)

    def disconnected(cl, ud, flags, reason, properties):
        logging.warning('MQTT disconnected: %s', reason)

    client.on_connect = connected
    client.on_message = on_message
    client.on_disconnect = disconnected
    client.reconnect_delay_set(1, 30)
    client.connect_async(c['mqtt_host'], c['mqtt_port'], 60)
    client.loop_start()

    try:
        while True:
            with lock:
                paused = compass_release

            if paused:
                time.sleep(0.5)
                continue

            try:
                with serial.Serial(c['serial_port'], 9600, timeout=.2, rtscts=False, dsrdtr=False, xonxoff=False) as ser:
                    f = Framer()
                    with lock:
                        states.clear()
                        attrs.clear()
                        serial_open = True
                        healthy = False
                        panel = 'Unknown'
                        ready = 'None'
                        ha_alarm_state = 'None'
                        if client.is_connected():
                            sync()

                    logging.info('Listening on %s; requesting initial status', c['serial_port'])
                    ser.write(build_frame('zs00'))
                    pending = 'zs'
                    deadline = time.monotonic() + 5
                    next_poll = 0
                    got_report = False
                    refresh = False

                    while True:
                        with lock:
                            if compass_release:
                                logging.info('Closing %s for Compass programming', c['serial_port'])
                                break

                        for raw in f.feed(ser.read(ser.in_waiting or 1)):
                            if not raw:
                                continue
                            try:
                                kind, data = validate(raw)
                                logging.info('RX %s', raw.decode())
                                with lock:
                                    if kind == b'ZS' and pending == 'zs':
                                        values = snapshot(raw)
                                        if values is not None:
                                            for key in zones:
                                                if key not in values:
                                                    continue
                                                v = values[key]
                                                states[key] = 'ON' if v & 1 else 'OFF'
                                                attrs[key] = {
                                                    'snapshot_bypassed': bool(v & 8),
                                                    'snapshot_trouble': bool(v & 2),
                                                    'snapshot_alarm': bool(v & 4),
                                                    'snapshot_time': datetime.now().isoformat()
                                                }
                                            got_report = True
                                            logging.info('Initial zone snapshot: %d configured zones', len(states))

                                    elif kind == b'AS' and pending == 'as' and len(data) == 8:
                                        code = chr(data[0])
                                        panel, ready, ha_alarm_state = arming(code)
                                        got_report = True
                                        if client.is_connected():
                                            pub(base + '/panel_status', panel)
                                            pub(base + '/panel_ready', ready)
                                            pub(base + '/alarm/state', ha_alarm_state)
                                        logging.info('Partition 1: %s (%s)', panel, ha_alarm_state)

                                    elif kind == b'OK' and pending and got_report:
                                        if pending == 'zs':
                                            pending = None
                                            next_poll = 0
                                        elif pending == 'cmd':
                                            pending = None
                                            next_poll = 0
                                        else:
                                            pending = None
                                            next_poll = 0 if refresh else time.monotonic() + 60
                                            refresh = False
                                            first = not healthy
                                            healthy = True
                                            if first and client.is_connected():
                                                sync()

                                    elif kind == b'nq':
                                        if len(data) == 19 and data[:2] in (b'B7', b'07', b'08') and data[2:5] == b'000' and data[8:9] == b'1':
                                            user = data[5:8].decode()
                                            if data[:2] == b'B7':
                                                panel, ha_alarm_state = 'Armed Stay', 'armed_home'
                                            elif data[:2] == b'07':
                                                panel, ha_alarm_state = 'Armed Away', 'armed_away'
                                            else:
                                                panel, ha_alarm_state = 'Disarmed', 'disarmed'
                                            ready = 'None'
                                            logging.info('Partition 1 event: %s; user %s (%s)', panel, user, users.get(user, 'unmapped'))
                                            if client.is_connected():
                                                pub(base + '/panel_status', panel)
                                                pub(base + '/panel_ready', ready)
                                                pub(base + '/alarm/state', ha_alarm_state)
                                            if pending:
                                                refresh = True
                                            else:
                                                next_poll = 0
                                            continue

                                        try:
                                            z, state = decode(raw)
                                        except ValueError:
                                            continue
                                        key = str(z)
                                        if key not in zones:
                                            continue
                                        states[key] = state
                                        logging.info('Zone %03d %s %s', z, zones[key]['name'], state)
                                        if client.is_connected():
                                            pub(f'{base}/zone/{key}', state)

                            except ValueError as e:
                                logging.warning('%s: %r', e, raw)

                        now = time.monotonic()
                        if pending and now >= deadline:
                            raise serial.SerialException('Request timed out: ' + pending)

                        if not pending:
                            cmd_item = None
                            with lock:
                                while tx_queue and cmd_item is None:
                                    item = tx_queue.popleft()
                                    if now - item[2] > COMMAND_MAX_AGE:
                                        logging.warning('Dropped expired %s command', item[0])
                                    else:
                                        cmd_item = item
                            if cmd_item:
                                cmd_name, cmd_bytes, _ = cmd_item
                                logging.info('TX %s command (user %s)', cmd_name, user_id)
                                ser.write(cmd_bytes)
                                pending = 'cmd'
                                got_report = True
                                deadline = now + 5
                            elif now >= next_poll:
                                ser.write(build_frame('as00'))
                                pending = 'as'
                                got_report = False
                                deadline = now + 5

                with lock:
                    serial_open = False
                    healthy = False
                    drop_queued('serial port closed')
                    if client.is_connected():
                        pub(base + '/availability', 'offline')

            except (serial.SerialException, OSError) as e:
                with lock:
                    serial_open = False
                    healthy = False
                    states.clear()
                    attrs.clear()
                    panel = "Unknown"
                    ready = "None"
                    ha_alarm_state = "None"
                    drop_queued('serial connection lost')
                    if client.is_connected():
                        pub(base + '/availability', 'offline')
                logging.warning('Serial error: %s; retry in 5 seconds', e)
                time.sleep(5)

    except KeyboardInterrupt:
        logging.info('Stopping bridge')
    finally:
        if client.is_connected():
            try:
                client.publish(base + '/availability', 'offline', qos=1, retain=True).wait_for_publish(timeout=3)
            except Exception:
                pass
        client.disconnect()
        client.loop_stop()


if __name__ == '__main__':
    main()
