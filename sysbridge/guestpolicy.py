"""What a guest may not ask sysbridge (SR-04, SR-05; docs/security-review.md).

A guest is the code running inside an emulator: a 3DS title (Azahar's eos:sb service) or a DS/DSi ROM (melonDS's mailbox). The emulators
only forward lines from titles/ROMs that are ours, but a hole in that gate, or in one of our own apps, must not become a way into the
device. So the emulators wrap every guest line as {"via":"3ds"|"ds","line":"<the guest's text>"} (sb_guest.h) and sysbridge refuses the
requests below for any wrapped line. "Native" callers (the overlay, the services, ssh) send the bare line and are not affected.

Refused: what reveals or replaces the SSH password, and what turns SSH or adb on. Turning them off stays allowed. Only a native path with an
on-device confirm may do the rest."""

GUESTS = ("3ds", "ds")
PASSWORD_CMDS = ("dev.password", "dev.password.new")
REMOTE_ACCESS_KEYS = ("dev.ssh.usb", "dev.ssh.wifi", "dev.adb.usb")


def refused(req):
    """True when this (already unwrapped) request may not come from a guest. Fails closed on odd shapes."""
    cmd = req.get("cmd")
    if not isinstance(cmd, str):
        return False  # the dispatcher rejects it
    if cmd.strip().lower() in PASSWORD_CMDS:
        return True
    if cmd == "settings.set":
        key = req.get("key")
        if not isinstance(key, str) or key in REMOTE_ACCESS_KEYS:
            return req.get("value", True) is not False
    return False
