# Security and beta limitations

Do not expose the broker or serial bridge directly to the internet. Restrict MQTT and HA access to authorized users and isolate the network. This version does not implement MQTT TLS; PINs can travel in plaintext. The bridge avoids explicit PIN logging on transmission, but incoming raw serial data and other diagnostics may contain sensitive information. Do not publish logs or local configuration.

Known issues in the unchanged v0.6 source: retained commands are not rejected; queued commands may survive communication failures; unknown alarm states can be reported as disarmed; Compass switch feedback indicates requested rather than confirmed closure; the switch has no independent bridge availability. A serial OK is not proof of the desired state. The queue is unbounded. Do not rely on this beta for unattended security control or life-safety decisions. Verify actual panel state independently. Use the physical keypad as the authoritative interface. Test failure recovery before deployment.

Report security issues privately to the repository maintainer; do not include credentials, personal zone layouts or live logs in public issues.
