# Protocol notes

Reference: Ademco K9571 (10/03), VISTA-128BP/VISTA-250BP Home Automation Setup Guide. Consult the documentation applicable to your panel revision.

The bridge uses printable ASCII frames with a two-character hexadecimal length, command or response body, reserved field, two-character hexadecimal checksum and CR/LF terminator. The length excludes CR/LF; the checksum is the two's complement of the sum of preceding ASCII bytes modulo 256. The implementation polls arming status and obtains an initial bank-1 zone snapshot, then processes enhanced zone fault/restore events. Unknown events are not a comprehensive alarm history. Partition 1 is the only partition interpreted for arming status. The physical panel remains authoritative.
