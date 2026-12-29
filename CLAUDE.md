# Vista MQTT Bridge

Local Python bridge between a Honeywell VISTA-128BPT alarm panel (RS-232) and Home Assistant (MQTT discovery). Runs on a Windows PC, started by Task Scheduler. All of the logic is in `vista_bridge.py`.

This code can arm and disarm a real alarm. Prefer small, reviewable changes.

## Safety rules

- Never send anything to the real panel, or publish to the live MQTT broker, without asking first. Test against a simulated serial port.
- Only one program can own the serial port. Do not start a second copy of the bridge while the live one is running.
- Never log or store PINs or outgoing command frames.
- This is a public repository. Never commit `config.json`, `users.json`, `zones.json` or logs. Use the `.example.json` files, with fictional zone names.
- The live copy is in a separate folder. Do not edit it; the owner copies tested versions across.
- Never show the alarm as disarmed unless the panel said so. Publish `None` (unknown in Home Assistant) when the state isn't known.
- Never send an arm or disarm command late. Drop it if the panel link is down or it is more than 5 seconds old.

## Protocol facts

Serial: 9600 baud, 8N1, no flow control.

Frame: `LL TT DATA 00 CC` + CR LF, no spaces.
- `LL`: length in hex, including `LL` and `CC`, excluding CR LF
- `TT`: case-sensitive type. Requests are lowercase, replies uppercase; live events are lowercase `nq`
- `CC`: two's complement of the sum of all preceding ASCII bytes, mod 256

| Request | Meaning | Reply |
|---|---|---|
| `as` | Arming status | `FV`, `AS`, `OK` |
| `zs` | Zone snapshot | `FV`, `ZS` reports, `OK` |
| `ah` + user (2) + PIN (4) | Arm Stay | `B7` event follows |
| `aa` + user (2) + PIN (4) | Arm Away | `07` event follows |
| `ad` + user (2) + PIN (4) | Disarm | `08` event follows |

- **Do not poll `zs`.** The Ademco K9571 guide says to send it only when first connecting. Zone changes arrive as events.
- `as` is polled every 60 seconds, and again after each arming event or command.
- `OK` means the request finished. It does not prove that the panel armed or disarmed; the event or next `AS` does.
- Keep one request outstanding at a time.

`AS` status letters (first character is partition 1): `D` disarmed and ready, `N` disarmed and not ready, `H` armed stay, `A` armed away. Treat anything else as unknown.

`nq` event codes seen on this panel: `F5` zone fault, `F6` zone restore, `B7` armed stay, `07` armed away, `08` disarmed.
- `07` is confirmed: after an Arm Away command on 2026-12-29, `AS` reported `A` and the `07` event arrived within a second.
- `AS` reports `A` right after arming, so there is no separate exit-delay state.
- The legacy `NQ` code table in the Ademco guide does not apply to `nq` events. For example, legacy `08` is silent panic.

Zone snapshot values are hex bit flags: 1 open, 2 trouble, 4 alarm, 8 bypassed. Only bank 1 (zones 1-64) is used.

## Status

v0.6.1 changes from v0.6.0:
1. Queued commands are dropped on disconnect and expire after 5 seconds; commands are rejected while the panel link is down
2. Retained arm/disarm messages are ignored
3. Unknown panel states publish as unknown instead of disarmed
4. Event `07` is decoded as Armed Away
5. `object_id` replaced by `default_entity_id` in discovery

Tested on the real panel, 2026-12-29: Arm Stay, Arm Away and Disarm from Home Assistant; event `07` decoding; Compass port release and resume.
Tested only in simulation: fixes 1-3.

## To do

- [ ] Tell Home Assistant when a command fails or gets no answer
- [ ] Limit repeated PIN attempts
- [ ] Optional MQTT TLS
- [ ] `triggered` alarm state. Blocked until this panel's alarm event codes are captured; do not guess them
- [ ] Make `--replay` read the bridge's own `RX` log lines
- [ ] Fix the example checksum in the `build_frame` docstring (`ah02123400` gives `36`, not `33`)
- [ ] Split `main()` into serial, panel and MQTT parts, with automated tests using a simulated panel
- [ ] README: merge the two introductions and resolve the license note
