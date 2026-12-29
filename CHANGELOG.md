# Changelog

## Unreleased

- Replace the example dashboard with a tile layout: active safety sensors first, a door summary, and a separate maintenance view.

## 0.6.1-beta

- Drop queued arm/disarm commands when the serial connection is lost, expire them after 5 seconds, and reject them while panel communication is down.
- Ignore retained arm/disarm messages.
- Report unrecognized panel states as unknown instead of disarmed.
- Decode event `07` as Armed Away, so keypad arming shows without waiting for the next poll.
- Replace the deprecated `object_id` discovery option with `default_entity_id`.
- Add `.gitignore` for local configuration and logs, and `CLAUDE.md` project notes.

Arm Stay, Arm Away, Disarm and Compass release were tested on a VISTA-128BPT. The first three fixes were tested only against a simulated panel.

## 0.6.0-beta

- Package the author's working v0.6 source unchanged.
- Native HA keypad with panel-side PIN authentication.
- Preserve monitoring and Compass release functionality.
- Add fictional configuration and dashboard examples, setup instructions and beta security disclosures.
