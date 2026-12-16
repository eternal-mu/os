"""Music rules for a put into the `music` root, and which app can play what. The device decides; Connect shows the reason.

Facts (docs/music.md has the sources): 3DS Sound plays .mp3 .m4a .mp4 .3gp from the SD card (AAC or MP3, 16-320 kbps, 32-48 kHz);
DSi Sound plays AAC only (.m4a .mp4 .3gp). Both ignore the "Nintendo 3DS" folder, show at most 100 files per folder and read
8 levels of folders. Refusals reuse the GAME_REFUSED error shape: {"reason", "message"}."""
from usbbridge.gamecheck import Refusal

EXT_3DS = {"mp3", "m4a", "mp4", "3gp"}
EXT_DSI = {"m4a", "mp4", "3gp"}
PER_FOLDER = 100          # files either app shows from one folder
MAX_TOTAL_3DS = 3000      # files 3DS Sound shows (DSi: community figure, same cap applied)
MAX_FOLDERS = 5           # folders below the library root: our two target levels (Music/EternalOS) + 5 stay inside the apps' 8

MSG = {
    "unknown_format": "This file type can't be played. Use a .mp3, .m4a, .mp4 or .3gp file.",
    "mismatch": "This file doesn't match its name, or it is damaged. Copy it again.",
    "bad_name": "File and folder names can't start with a dot.",
    "too_deep": "Folders are nested too deeply. Keep music within 5 folders.",
    "no_space": "Not enough free space on the device for this track.",
}


def ext_of(name):
    return name.rsplit(".", 1)[1].lower() if "." in name else ""


def check_name(comps, size):
    if any(c.startswith(".") for c in comps):
        raise Refusal("bad_name", MSG["bad_name"])
    if len(comps) - 1 > MAX_FOLDERS:
        raise Refusal("too_deep", MSG["too_deep"])
    if ext_of(comps[-1]) not in EXT_3DS:
        raise Refusal("unknown_format", MSG["unknown_format"])


def check_header(ext, read, size):
    """None = fine, int = needs that many leading bytes. MP4 family: 'ftyp' at 4. MP3: an ID3 tag or a frame sync."""
    ext = ext.lower()
    if ext not in EXT_3DS:
        raise Refusal("unknown_format", MSG["unknown_format"])
    n = 8 if ext != "mp3" else 4
    if size < n:
        raise Refusal("mismatch", MSG["mismatch"])
    b = read(0, n)
    if len(b) < n:
        return n
    if ext == "mp3":
        ok = b[:3] == b"ID3" or (b[0] == 0xFF and b[1] & 0xE0 == 0xE0)
    else:
        ok = b[4:8] == b"ftyp"
    if not ok:
        raise Refusal("mismatch", MSG["mismatch"])
    return None


class MusicCheck:
    name = staticmethod(check_name)
    header = staticmethod(check_header)
    no_space = staticmethod(lambda: Refusal("no_space", MSG["no_space"]))


MUSIC_CHECKS = {"music": MusicCheck}
