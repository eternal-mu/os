"""sysbridge's ota.* commands: a thin adapter from the OTA engine (../ota) to the socket API. All logic lives in ota/."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from backends import WifiError  # noqa: E402
from ota.api import OtaApi, from_file  # noqa: E402,F401
from ota.errors import OtaError  # noqa: E402
from update_bridge import error_info  # noqa: E402


def load(config_path, device, store_path, store_schema):
    """OtaApi from /etc/eternalos/ota.json, or None when the file is absent (a build without OTA)."""
    if not config_path or not os.path.exists(config_path):
        return None
    return from_file(config_path, device, store_path, store_schema)


def dispatch(api, cmd, req):
    if api is None:
        raise WifiError("ota_unavailable")
    try:
        return api.handle(cmd, req)
    except OtaError as e:
        api._failed(cmd.split(".", 1)[-1], e.code)  # only the codes in crashes.FAIL_CODES become a report (busy, offline, cancelled do not)  # the socket server turns WifiError.code into the reply's error string
        raise WifiError(e.code, error_info(e.code)["text"] if e.code == "clock" else None)
