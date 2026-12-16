"""3DS UI flows as native bottom-screen taps. Converted from tests/lib.sh (1280x800 window taps: x' = (x-373)*0.6, y' = (y-400)*0.6)."""
import time

SETTINGS = [(76, 158), (237, 227)]                 # HOME: Settings icon, then Open
INTERNET_SETTINGS = [(85, 91)]                     # System Settings > Internet Settings
SEARCH_AP = [(85, 91), (160, 224), (160, 224), (160, 224), (160, 56), (160, 51), (92, 158), (160, 51)]
# (Connection Settings, New Connection, ..., Manual Setup, Search for Access Point)
PICK_FIRST_AP, SAVE_OK, TEST_OK = (131, 100), (238, 206), (160, 206)
POWER_MENU_OFF, POWER_MENU_RESTART = (160, 120), (160, 160)   # assumed layout of the not-yet-built power menu


def taps(t, seq, wait=3):
    for x, y in seq:
        t.tap("bottom", x, y); time.sleep(wait)
