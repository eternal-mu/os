class ThemesError(Exception):
    """code: bad_request, not_found, bad_package, library_full, no_space, busy, no_home, no_theme_extdata, io (docs/themes.md section 4)."""

    def __init__(self, code, detail=""):
        super().__init__("%s: %s" % (code, detail) if detail else code)
        self.code, self.detail = code, detail
