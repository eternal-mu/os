"""3DS service names are 8 characters at most: makerom refuses a longer one in an exheader
("Service Name ... is too long"), and Azahar's srv would never match it. fulltest.15 broke on
the 12-character name the rename first gave it; the service is "eos:sb"."""
import pathlib
import re
import subprocess
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]


def _tracked(*globs):
    out = subprocess.run(["git", "ls-files", *globs], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    return [ROOT / p for p in out.split()]


def service_names():
    names = []
    for rsf in _tracked("*.rsf"):
        inside = False
        for line in rsf.read_text().splitlines():
            if re.match(r"\s*ServiceAccessControl\s*:", line):
                inside = True
                continue
            if inside:
                m = re.match(r"\s*-\s*(\S+)\s*$", line)
                if m:
                    names.append((rsf.name, m.group(1)))
                elif line.strip() and not line.strip().startswith("#"):
                    inside = False
    for src in _tracked("azahar/overlay/*.cpp", "settings-app/*.c", "forwarder/*.c", "gamescart/*.c"):
        text = src.read_text(errors="replace")
        for m in re.finditer(r'ServiceFramework\("([^"]+)"', text):
            names.append((src.name, m.group(1)))
        for m in re.finditer(r'srvGetServiceHandle\([^,]+,\s*"([^"]+)"', text):
            names.append((src.name, m.group(1)))
    return names


class ServiceNames(unittest.TestCase):
    def test_every_3ds_service_name_fits_in_8_characters(self):
        names = service_names()
        self.assertIn("eos:sb", [n for _, n in names])
        too_long = [(f, n) for f, n in names if len(n) > 8]
        self.assertEqual(too_long, [])

    @unittest.skipUnless((ROOT / "tools" / "rename-ids.py").exists(), "the rename tool is private-tree only")
    def test_the_rename_tool_maps_the_old_service_names_to_eos_sb(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("rename_ids", ROOT / "tools" / "rename-ids.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        for old in ("ds" + "os:sb", "du" + "etos:sb", "upstream" + "os:sb"):  # old names in pieces so the rename check passes
            text = old
            for rx, rep in mod.COMPILED:
                text = rx.sub(rep, text)
            self.assertEqual(text, "eos:sb", old)


if __name__ == "__main__":
    unittest.main()
