"""The Connect manage app bundle (connect/, built from the eternal.mu sources) lands in the image at /usr/share/eternalos/connect, where
usbbridge/wifi.py serves it: files, modes, the stale-file rule, and every asset the page names resolves through the server's own path rule.
Nothing here needs a device or a built image."""
import os
import posixpath
import re
import stat
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(REPO, "usbbridge"))
import wifi  # noqa: E402

BUNDLE = os.path.join(REPO, "connect")
SCRIPT = os.path.join(REPO, "image", "install-connect.sh")
DEST = os.path.join("usr", "share", "eternalos", "connect")


def install(src, root):
    return subprocess.run(["bash", SCRIPT, src, root], capture_output=True, text=True)


def files(top):
    return sorted(os.path.relpath(os.path.join(d, f), top) for d, _, fs in os.walk(top) for f in fs)


class ConnectBundle(unittest.TestCase):
    def test_bundle_lands_in_the_served_directory(self):
        with tempfile.TemporaryDirectory() as root:
            r = install(BUNDLE, root)
            self.assertEqual(r.returncode, 0, r.stderr)
            dest = os.path.join(root, DEST)
            self.assertEqual(files(dest), files(BUNDLE))
            self.assertIn("index.html", files(dest))
            for f in files(dest):
                p = os.path.join(dest, f)
                self.assertFalse(os.path.islink(p))
                self.assertEqual(stat.S_IMODE(os.stat(p).st_mode), 0o644, f)

    def test_every_asset_the_page_names_is_relative_and_served(self):
        with tempfile.TemporaryDirectory() as root:
            self.assertEqual(install(BUNDLE, root).returncode, 0)
            dest = os.path.join(root, DEST)
            html = open(os.path.join(dest, "index.html"), encoding="utf-8").read()
            refs = re.findall(r'(?:src|href)="([^"#]+)"', html)
            self.assertTrue(refs)
            for ref in refs:
                self.assertFalse(re.match(r"(?:[a-z]+:|/)", ref), "not a relative path: " + ref)
                served = wifi._static_path(dest, "/" + ref)
                self.assertTrue(served and os.path.isfile(served), ref)
            self.assertIsNotNone(wifi._static_path(dest, "/"))   # `/` is index.html
            css = open(os.path.join(dest, "app.css"), encoding="utf-8").read()
            self.assertIsNone(re.search(r"url\(\s*[\"']?(?:/|https?:)", css))

    def test_every_file_the_style_names_is_served_with_its_own_type(self):
        # the icon font is its own file (font-src 'self'; a data: font is refused), and the type must not hang on the host's mime.types
        with tempfile.TemporaryDirectory() as root:
            self.assertEqual(install(BUNDLE, root).returncode, 0)
            dest = os.path.join(root, DEST)
            css = open(os.path.join(dest, "app.css"), encoding="utf-8").read()
            refs = [r for r in re.findall(r"url\(\s*[\"']?([^\"')]+)", css) if not r.startswith("data:")]
            self.assertTrue(any(r.endswith(".woff2") for r in refs), refs)
            for ref in refs:
                path = posixpath.normpath("/" + ref)   # what a browser asks for, relative to /app.css
                served = wifi._static_path(dest, path)
                self.assertTrue(served and os.path.isfile(served), ref)
                self.assertIn(os.path.splitext(ref)[1], wifi.TYPES, ref)
            self.assertEqual(wifi.TYPES[".woff2"], "font/woff2")

    def test_no_external_fetch_in_the_page_or_style(self):
        for name in ("index.html", "app.css"):
            text = open(os.path.join(BUNDLE, name), encoding="utf-8").read()
            self.assertIsNone(re.search(r"(?:src|href)=\"https?:|@import|url\(\s*[\"']?https?:", text), name)

    def test_a_smaller_bundle_leaves_no_stale_file(self):
        with tempfile.TemporaryDirectory() as root, tempfile.TemporaryDirectory() as small:
            self.assertEqual(install(BUNDLE, root).returncode, 0)
            with open(os.path.join(small, "index.html"), "w") as f:
                f.write("<!doctype html>")
            self.assertEqual(install(small, root).returncode, 0)
            self.assertEqual(files(os.path.join(root, DEST)), ["index.html"])

    def test_refuses_a_bundle_without_index_or_with_a_symlink(self):
        with tempfile.TemporaryDirectory() as root, tempfile.TemporaryDirectory() as bad:
            r = install(bad, root)
            self.assertNotEqual(r.returncode, 0)
            self.assertFalse(os.path.exists(os.path.join(root, DEST)))
            open(os.path.join(bad, "index.html"), "w").close()
            os.symlink("/etc/passwd", os.path.join(bad, "app.js"))
            self.assertNotEqual(install(bad, root).returncode, 0)
            self.assertFalse(os.path.exists(os.path.join(root, DEST)))

    def test_the_image_build_installs_it(self):
        text = open(os.path.join(REPO, "image", "build-system.sh"), encoding="utf-8").read()
        self.assertIn("image/install-connect.sh' '$HERE/connect'", text)
        self.assertTrue(os.access(SCRIPT, os.X_OK))


if __name__ == "__main__":
    unittest.main()
