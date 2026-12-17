"""Write rules for a put into the `art` root (games/art.py has the file rules): the path is exactly <game id>/<icon.png|banner.png>, at most 1 MiB, and
the leading bytes are a PNG header that fits that slot. Anything else is refused with the GAME_REFUSED reason shape; a refused upload leaves nothing."""
from games import art as A

from .gamecheck import Refusal

MSG = {
    "bad_name": "Art goes in <game id>/icon.png or <game id>/banner.png.",
    "too_big": "This image is too big. Keep art under 1 MiB.",
    "mismatch": "This image doesn't fit its slot (icon: PNG up to 48x48, banner: PNG 256x128), or it is damaged.",
    "no_space": "Not enough free space on the device for this image.",
}


def check_name(comps, size):
    if len(comps) != 2 or not A.GID_RE.match(comps[0]) or comps[1] not in A.FILES:
        raise Refusal("bad_name", MSG["bad_name"])
    if size > A.MAX_BYTES:
        raise Refusal("too_big", MSG["too_big"])


def check_header(ext, read, size, comps):
    """None = fine, int = needs that many leading bytes."""
    if size < A.IHDR_END:
        raise Refusal("mismatch", MSG["mismatch"])
    b = read(0, A.IHDR_END)
    if len(b) < A.IHDR_END:
        return A.IHDR_END
    if not A.header_ok(A.FILES[comps[-1]], b):
        raise Refusal("mismatch", MSG["mismatch"])
    return None


class ArtCheck:
    name = staticmethod(check_name)
    header = staticmethod(check_header)
    wants_path = True
    no_space = staticmethod(lambda: Refusal("no_space", MSG["no_space"]))


ART_CHECKS = {"art": ArtCheck}
