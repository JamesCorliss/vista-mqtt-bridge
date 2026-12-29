# Vista MQTT Bridge

Local Python bridge for Honeywell Vista-128BPT security panels and Home Assistant, using RS-232 and MQTT discovery. No cloud service is needed.

**v0.6.1-beta**. Community project, not affiliated with Honeywell or Resideo.

## Project background

This project started out of frustration with Home Assistant losing access to Honeywell's Total Connect cloud service. I wanted a solution that operated entirely locally, without dependence on an external cloud service. This project accomplishes that.

A Windows PC running the Python bridge acts as the intermediary between the VISTA alarm panel's RS-232 interface and the Home Assistant server, communicating through MQTT. This is much faster than polling the cloud, and it makes real-time use of alarm sensors possible in automations.

AI was extremely helpful throughout much of the development process, particularly in decoding the panel's communications protocol and implementing MQTT discovery. Unfortunately, when I reached the implementation of the Arm and Disarm commands, ChatGPT 6.2 became considerably less helpful and began talking in circles. Version 0.6.1 was created with the help of Claude.

## Features

- Real-time zone conditions
- Partition 1 arming status and readiness
- Native Home Assistant alarm keypad for Arm Stay, Arm Away and Disarm, with the PIN checked by the panel
- Compass serial-port release
- User labels and rotating logs

## Compatibility and limits

- Tested by the author on a Vista-128BPT-12 with Windows and Home Assistant Mosquitto. Other panels, partitions and operating systems are unverified.
- The initial zone snapshot covers zones 1–64.
- This is not a complete alarm or event reporting system. Home Assistant does not show when the alarm has been triggered.

See [SECURITY.md](SECURITY.md) for known limitations before enabling control.

## Disclaimer

This software works for me, with my particular panel and configuration. It has not been independently tested, and I make no claims regarding its reliability, compatibility, security, or fitness for any particular purpose.

My installation is not UL-listed, and I do not rely on this integration for security or life-safety functions.

I am making this project available in the hope that others will find it useful, improve upon it, and retain local control of equipment they already own.

Review the code, understand its limitations, and thoroughly test it in your own environment before committing to its use.

## Vista panel programming

The following programming settings were used successfully on the tested Vista-128BPT-12. They are the tested configuration, not an independently established minimum set of requirements. Verify field definitions against the programming manual for your panel model and revision before making changes.

| Programming field | Description | Tested value |
| --- | --- | --- |
| `*05` | System Events Notify | `1` |
| `*14` | RS-232 Interface Enable | `1` |
| `1*70` | Event Log Types | `11111` |
| `1*72` | Event Log Printer | `0` |
| `1*78` | Extended Home Control Events | `1` |
| `1*79` | Home Control Event Types | `11111` |
| `1*80` | Log Faults and Restores | `1` |

Extended home control events and fault/restore reporting support the bridge's event decoder and zone monitoring. The tested serial connection uses TB4 (TX, RX and ground), 9600 baud, 8N1, without flow control.

## Installation

Use a dedicated RS-232 connection compatible with the panel (not a TTL UART). Consult the manufacturer’s wiring and programming instructions. The tested installation uses 9600 baud, 8 data bits, no parity, one stop bit and no flow control. Close Compass before starting the bridge. Have a qualified installer verify panel settings; do not alter life-safety or central station reporting settings merely to install this software.

Install Python 3 and enable the MQTT integration in Home Assistant. Create a dedicated broker account with restricted topic permissions. On Windows, open PowerShell in the repository folder:

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item config.example.json config.json
Copy-Item zones.example.json zones.json
Copy-Item users.example.json users.json
```

Edit the local files: set the serial port, broker address and credentials; replace example zones with your own zone numbers and HA device classes. User labels are optional and use three-digit event user identifiers. The configured user ID identifies the panel user for keypad requests; no PIN belongs in the configuration. Keep all local files private.

```powershell
.\.venv\Scripts\python.exe vista_bridge.py
```

Check the MQTT integration for Vista Local entities and compare reported conditions with the physical keypad. Use the example dashboard in `examples/dashboard.yaml` via the HA raw dashboard editor; adjust entity IDs to match your actual registry. Example zones are fictional. The dashboard uses only built-in cards. The author runs the same layout with a different set of zones; the example itself has not been loaded in Home Assistant.

For unattended startup, use Windows Task Scheduler with a startup trigger (e.g. 30-second delay), the full path to the virtual environment Python executable, `vista_bridge.py` as the argument, and the repository directory as Start in. Run only one bridge instance. Confirm that it starts after reboot.

## Compass

The release switch requests serial-port closure. Confirm closure in the bridge log before opening Compass. Close Compass before resuming the bridge; check that zone and panel status refresh.

## Troubleshooting

Check serial-port ownership, panel settings, broker credentials, MQTT discovery and `vista_bridge.log`. Compare states with the physical keypad. Keep logs private. If communication fails, rely on the physical panel, not HA. See SECURITY.md for known limitations before enabling control.

## License

[MIT](LICENSE). You are free to use, change, share and sell this software, as long as you keep the copyright and license notice with it.
