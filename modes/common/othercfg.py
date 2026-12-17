"""The Other home's own settings files, read and rewritten (docs/home-settings.md; sysbridge/homesync.py is the only caller). Pure bytes in, bytes out.

Two files hold what the home shares, both in the user's own store (no Nintendo code or asset is read or written):
- `<mlc01>/usr/save/system/act/<8 hex>/account.dat`: the account Other keeps for the Other Menu, `Key=Value` lines after the line `AccountInstance_20120705`.
  `MiiName` is the account name (22 bytes, UTF-16BE, hex: up to 10 characters then NULs), `BirthMonth` and `BirthDay` are hex numbers (0 = never set).
  `MiiData` (the Mii itself, art, with its own CRC) is never touched.
- Other's `settings.xml`: `<console_language>` (the numbering the three DS family homes use for ja en fr de it es; 6 and up are not shared) and
  `<Account><PersistentId>` (decimal, the selected account: 2147483649 is directory 80000001).
The Other Menu itself writes none of these under Other (its system-config writes are unsupported there); they change in Other's own account and language
dialogs and in EternalOS Settings. There is no time zone or clock in either file (Other follows the host clock) and no saved network (Other uses the host's)."""
import re
import xml.etree.ElementTree as ET

import guestcfg
from guestcfg import FormatError

MAGIC = b"AccountInstance_20120705"
NAME_BYTES, NAME_UNITS = 22, 10
REQUIRED = ("PersistentId", "MiiData", "MiiName", "BirthYear", "BirthMonth", "BirthDay", "Gender", "Country", "AccountPasswordCache")
LANG_ID = {v: k for k, v in guestcfg.LANG.items()}
_LANG_EL = re.compile(rb"<console_language>([^<]*)</console_language>")   # linear: the value is trimmed after the match (a \s*...\s* pair around a lazy group backtracks cubically, SR-24)
_BDAY = re.compile(r"(\d{1,2})-(\d{1,2})")


def _parse(data):
    """-> (header, [[key, value]...] in order) of an account file; FormatError for anything that is not exactly that."""
    if not isinstance(data, (bytes, bytearray)) or not data.startswith(MAGIC + b"\n") or not data.endswith(b"\n"):
        raise FormatError("not an account file")
    try:
        text = bytes(data).decode("utf-8")
    except UnicodeDecodeError:
        raise FormatError("account file is not text")
    rows, seen = [], set()
    for line in text.split("\n")[1:]:
        if not line:
            continue
        k, eq, v = line.partition("=")
        if not eq or not k or k in seen:
            raise FormatError("account line")
        seen.add(k)
        rows.append([k, v])
    d = dict(rows)                                      # Other writes all of these; a file missing one or cut short is not trusted
    if not all(k in d for k in REQUIRED) or not re.fullmatch(r"[0-9a-f]{192}", d["MiiData"]) or not re.fullmatch(r"[0-9a-f]{64}", d["AccountPasswordCache"]):
        raise FormatError("account file incomplete")
    return rows


def _hex(v):
    if not re.fullmatch(r"[0-9a-f]{1,8}", v):
        raise FormatError("account number")
    return int(v, 16)


def _name(v):
    if not re.fullmatch(r"(?:[0-9a-f]{2}){%d}" % NAME_BYTES, v):
        raise FormatError("account name")
    try:
        s = bytes.fromhex(v).decode("utf-16-be").split("\0", 1)[0]
    except UnicodeDecodeError:
        raise FormatError("account name")
    return s if s.strip() else None


def account_read(data):
    """-> {"nickname": str|None, "birthday": "M-D"|None}. FormatError when the file is not an account file (nothing is applied from it)."""
    d = dict(_parse(data))
    m, day = _hex(d["BirthMonth"]), _hex(d["BirthDay"])
    return {"nickname": _name(d["MiiName"]), "birthday": "%d-%d" % (m, day) if 1 <= m <= 12 and 1 <= day <= 31 else None}


def account_put(data, nickname=None, birthday=None):
    """The account file with the name and/or birthday set; every other byte stays. ValueError for a value the account cannot hold (before anything is
    built); FormatError for a file that is not an account file."""
    account_read(data)                                  # a file that does not read cleanly is not rewritten
    rows = _parse(data)
    d = dict(rows)
    new = {}
    if nickname is not None:
        try:
            raw = nickname.encode("utf-16-be") if isinstance(nickname, str) else b""
        except UnicodeEncodeError:
            raw = b""
        if not raw or not nickname.strip() or any(ord(c) < 32 or ord(c) == 127 for c in nickname) or len(raw) > NAME_UNITS * 2:
            raise ValueError("bad_value")
        new["MiiName"] = raw.ljust(NAME_BYTES, b"\0").hex()
    if birthday is not None:
        m = _BDAY.fullmatch(birthday) if isinstance(birthday, str) else None
        if not m or not (1 <= int(m[1]) <= 12 and 1 <= int(m[2]) <= 31):
            raise ValueError("bad_value")
        new["BirthMonth"], new["BirthDay"] = "%x" % int(m[1]), "%x" % int(m[2])
    if all(d[k] == v for k, v in new.items()):
        return bytes(data)
    out = [bytes(data).split(b"\n", 1)[0]]
    for k, v in rows:
        out.append(("%s=%s" % (k, new.get(k, v))).encode())
    return b"\n".join(out) + b"\n"


def _check_settings(data):
    try:
        root = ET.fromstring(bytes(data))
    except (ET.ParseError, ValueError, TypeError):
        raise FormatError("settings.xml")
    if root.tag != "content":
        raise FormatError("settings.xml")
    return root


def lang_read(data):
    """The console language as a store code (ja en fr de it es), None when it is not one of those or the element is missing. FormatError when the
    bytes are not Other's settings."""
    _check_settings(data)
    m = _LANG_EL.search(bytes(data))
    if not m or not re.fullmatch(rb"\d{1,2}", m[1].strip()):
        return None
    return guestcfg.LANG.get(int(m[1].strip()))


def lang_put(data, lang):
    """settings.xml with `<console_language>` set to `lang`, every other byte as it was (the element is added when absent)."""
    if lang not in LANG_ID:
        raise ValueError("bad_value")
    _check_settings(data)
    data, n = bytes(data), LANG_ID[lang]
    if lang_read(data) == lang:
        return data
    el = b"<console_language>%d</console_language>" % n
    if _LANG_EL.search(data):
        return _LANG_EL.sub(lambda _m: el, data, count=1)
    i = data.rfind(b"</content>")
    if i < 0:
        raise FormatError("settings.xml")
    return data[:i] + b"    " + el + b"\n" + data[i:]


def account_id(settings, dirs):
    """The account directory (8 hex) the menu uses: the one `<Account><PersistentId>` of settings.xml selects; with no settings, the only one there is.
    None when it cannot be told (several, none, or a selected one with no directory)."""
    dirs = [d for d in dirs if re.fullmatch(r"[0-9a-f]{8}", d)]
    pid = None
    if settings is not None:
        try:
            pid = _check_settings(settings).findtext("Account/PersistentId")
        except FormatError:
            pid = None
    if pid is not None:
        pid = pid.strip()
        if not re.fullmatch(r"\d{1,10}", pid) or int(pid) > 0xFFFFFFFF:
            return None
        return "%08x" % int(pid) if "%08x" % int(pid) in dirs else None
    return dirs[0] if len(dirs) == 1 else None
