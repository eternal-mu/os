"""devices/rgds/card/overlay/etc/eternalos/storage.sh: the first-boot grow of the `games` (ETERNALOS) partition, driven end to end with fake
sfdisk / mkfs.exfat / mount / umount / df / sync / cp on PATH and temp dirs (no root, no devices).

The volume is a directory ($F/fs). A "mount" is a symlink to it; mkfs.exfat empties it; sfdisk raises the partition size in a fake sysfs.
A power cut is a SIGKILL of the script from inside a fake tool (CUT=...), after which the next run must finish the job with every file intact.

CUT forms:  after:<state>      killed right after that state was written (the fake sync sees it)
            mid:<state>        killed half way through the copy that runs in that state (fake cp)
            tool:sfdisk|mkfs   killed right after that tool finished its work
"""
import hashlib
import os
import shutil
import signal
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "devices/rgds/card/overlay/etc/eternalos/storage.sh"
SHIPPED_128, SHIPPED_1G, BIG = 262144, 2097152, 6000000

FAKES = {
"mount": r'''#!/bin/sh
# mount [-t type] [-o opts] DEV TARGET : a mount is a symlink to the fake volume
type=; opts=
while [ $# -gt 2 ]; do case $1 in -t) type=$2; shift 2;; -o) opts=$2; shift 2;; *) shift;; esac; done
[ "$type" = tmpfs ] && exit 0
echo "mount $type $opts $2" >> "$F/calls"
[ -e "$F/fail_mount" ] && exit 1
rmdir "$2" 2>/dev/null; rm -f "$2"; ln -s "$F/fs" "$2"
''',
"umount": r'''#!/bin/sh
echo "umount $1" >> "$F/calls"
[ -e "$F/fail_umount" ] && exit 1
rm -f "$1"; mkdir -p "$1"
''',
"mountpoint": '#!/bin/sh\n[ -L "$2" ]\n',
"sfdisk": r'''#!/bin/sh
echo "sfdisk $*" >> "$F/calls"
case "$*" in *--relocate*) exit 0;; esac
[ -e "$F/fail_sfdisk" ] && exit 1
cat >/dev/null; echo $BIG > "$F/sys/games/size"
[ "$CUT" = tool:sfdisk ] && kill -9 $PPID
exit 0
''',
"mkfs.exfat": r'''#!/bin/sh
st=$(cat "$STASH/state" 2>/dev/null || echo none)
ok=none; [ -d "$STASH/files" ] && { if [ -z "$(ls -A "$F/fs")" ]; then ok=emptyfs; elif diff -r "$F/fs" "$STASH/files" >/dev/null 2>&1; then ok=same; else ok=differs; fi; }
echo "mkfs state=$st stash=$ok $*" >> "$F/calls"
[ -e "$F/fail_mkfs" ] && exit 1
find "$F/fs" -mindepth 1 -delete
[ "$CUT" = tool:mkfs ] && kill -9 $PPID
exit 0
''',
"partx": "#!/bin/sh\nexit 0\n", "blockdev": "#!/bin/sh\nexit 0\n", "udevadm": "#!/bin/sh\nexit 0\n",
"exfatlabel": "#!/bin/sh\nexit 0\n", "sleep": "#!/bin/sh\nexit 0\n",
"df": r'''#!/bin/sh
echo "Filesystem 1024-blocks Used Available Capacity Mounted"
echo "fake 100000000 1 $(cat "$F/df_avail") 1% /data"
''',
# the second sync of a state write (after the rename) is where "after:<state>" cuts
"sync": r'''#!/bin/sh
case "$CUT" in after:*) [ "$(cat "$STASH/state" 2>/dev/null)" = "${CUT#after:}" ] && kill -9 $PPID;; esac
exit 0
''',
"cp": r'''#!/bin/sh
state=$(cat "$STASH/state" 2>/dev/null)
[ -e "$F/fail_cp" ] && [ "$state" = stashing ] && exit 1
case "$CUT" in mid:*) if [ "$state" = "${CUT#mid:}" ]; then
  eval "src=\${$(($#-1))}; dst=\${$#}"
  /bin/mkdir -p "$dst"; first=$(cd "$src" && ls -A | head -1); /bin/cp -R "$src/$first" "$dst/"; kill -9 $PPID; fi;; esac
/bin/cp "$@"; rc=$?
# a copy that comes out wrong: flip a byte in the stash after it was made (same size, only a checksum sees it)
if [ -e "$F/corrupt_stash" ] && [ "$state" = stashing ]; then f=$(find "$STASH/files" -type f -size +0 | head -1); [ -n "$f" ] && printf 'X' | dd of="$f" bs=1 seek=0 count=1 conv=notrunc 2>/dev/null; fi
exit $rc
''',
}


def make_tree(root: Path):
    """A user's card: nested folders, spaces and unicode in names, an empty file, an empty folder, a ~1 MiB blob."""
    files = {
        "system/3ds/aes_keys.txt": b"slot0x2CKeyX=0123\n" * 40,
        "system/ds/bios7.bin": bytes(range(256)) * 16,
        "system/dsi/nand.bin": os.urandom(1 << 20),
        "games/ds/My Game (EU) é.nds": os.urandom(5000),
        "games/3ds/empty.bin": b"",
        "saves/a b/c.sav": b"\x00\x01\x02" * 100,
        "note.txt": b"hello\n",
    }
    for rel, data in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    (root / "updates/empty-folder").mkdir(parents=True)
    return files


def snapshot(root: Path):
    out = {}
    for p in sorted(root.rglob("*")):
        rel = str(p.relative_to(root))
        out[rel] = None if p.is_dir() else hashlib.sha256(p.read_bytes()).hexdigest()
    return out


class Base(unittest.TestCase):
    def setUp(self):
        self.t = Path(tempfile.mkdtemp(prefix="sg-"))
        self.addCleanup(shutil.rmtree, self.t, True)
        self.F = self.t / "f"
        self.bin = self.t / "bin"
        self.bin.mkdir(parents=True)
        for name, body in FAKES.items():
            p = self.bin / name
            p.write_text(body)
            p.chmod(p.stat().st_mode | stat.S_IXUSR)
        (self.F / "fs").mkdir(parents=True)
        (self.F / "dev").mkdir()
        (self.F / "dev/games").write_text("")
        (self.F / "sys/games").mkdir(parents=True)
        (self.F / "sys/games/partition").write_text("7\n")
        self.data = self.t / "data"
        self.data.mkdir()
        self.mnt = self.t / "storage/eternalos"
        self.stash = self.data / ".eternalos-grow-stash"
        self.mark = self.data / ".eternalos-games-grown"
        self.fs = self.F / "fs"
        self.set_size(SHIPPED_1G)
        self.set_avail_mib(1000)

    def set_size(self, sectors):
        (self.F / "sys/games/size").write_text(f"{sectors}\n")

    def set_avail_mib(self, mib):
        (self.F / "df_avail").write_text(f"{mib * 1024}\n")

    def flag(self, name):
        (self.F / name).write_text("")

    def calls(self):
        p = self.F / "calls"
        return p.read_text().splitlines() if p.exists() else []

    def n(self, prefix):
        return [c for c in self.calls() if c.startswith(prefix)]

    def run_script(self, cut=None, **env):
        # a power cut loses the mounts (the symlinks) and leaves everything on disk as it was
        for d in (self.mnt, self.t / "run/g"):
            if d.is_symlink():
                d.unlink()
        e = dict(os.environ, PATH=f"{self.bin}:{os.environ['PATH']}", F=str(self.F), STASH=str(self.stash), BIG=str(BIG),
                 GAMES_DEV=str(self.F / "dev/games"), GAMES_DEV_IS_FILE="1", GAMES_SYSFS=str(self.F / "sys"),
                 GAMES_MNT=str(self.mnt), GROW_MARK=str(self.mark), GROW_DATA=str(self.data), GROW_STASH=str(self.stash),
                 ETERNALOS_RUN=str(self.t / "run"), STORAGE_ROOT=str(self.t / "storage"), LICENCES_SRC=str(self.t / "no-licences"))
        e.pop("CUT", None)
        if cut:
            e["CUT"] = cut
        e.update(env)
        return subprocess.run(["sh", str(SCRIPT)], env=e, capture_output=True, text=True, timeout=120)

    def log(self):
        p = self.t / "run/storage.log"
        return p.read_text() if p.exists() else ""

    def assertKept(self, before):
        """every folder and file that was on the volume is still there, byte for byte (the script adds the standard folders after it)"""
        now = snapshot(self.fs)
        self.assertEqual({k: now.get(k, "MISSING") for k in before}, before)

    def assert_untouched(self, before):
        self.assertKept(before)
        self.assertEqual(self.n("sfdisk -q") + self.n("mkfs"), [])
        self.assertFalse(self.mark.exists())


class EmptyVolume(Base):
    def test_empty_volume_grows_and_is_reformatted(self):
        r = self.run_script()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(self.n("sfdisk -q")), 1)
        self.assertEqual(len(self.n("mkfs")), 1)
        self.assertIn("-L ETERNALOS ", self.n("mkfs")[0] + " ")   # the drive the user sees is named ETERNALOS, never the old ETERNALOS
        self.assertNotIn("ETERNALOS" + "OS", self.n("mkfs")[0])
        self.assertTrue(self.mark.exists())
        self.assertFalse(self.stash.exists())
        self.assertIn("games grown", self.log())

    def test_empty_volume_grows_whatever_its_current_size(self):
        self.set_size(BIG)  # empty path is unchanged: no size test (a cut between sfdisk and mkfs must be redone)
        self.run_script()
        self.assertEqual(len(self.n("mkfs")), 1)

    def test_mark_means_nothing_is_touched(self):
        self.mark.write_text("")
        make_tree(self.fs)
        before = snapshot(self.fs)
        r = self.run_script()
        self.assertEqual(r.returncode, 0)
        self.assertKept(before)
        self.assertEqual(self.n("sfdisk") + self.n("mkfs") + self.n("mount exfat ro"), [])


class FailSafe(Base):
    def test_no_device_does_nothing(self):
        (self.F / "dev/games").unlink()
        r = self.run_script()
        self.assertEqual(r.returncode, 0)
        self.assertEqual(self.calls(), [])

    def test_mount_failure_does_not_grow(self):
        make_tree(self.fs)
        before = snapshot(self.fs)
        self.flag("fail_mount")
        self.run_script()
        self.assert_untouched(before)

    def test_unmount_failure_after_checking_does_not_grow(self):
        make_tree(self.fs)
        before = snapshot(self.fs)
        self.flag("fail_umount")
        self.run_script()
        self.assert_untouched(before)

    def test_partition_that_is_not_number_7_is_left_alone(self):
        make_tree(self.fs)
        before = snapshot(self.fs)
        (self.F / "sys/games/partition").write_text("5\n")
        self.run_script()
        self.assert_untouched(before)

    def test_stash_copy_failure_never_reaches_mkfs(self):
        make_tree(self.fs)
        before = snapshot(self.fs)
        self.flag("fail_cp")
        self.run_script()
        self.assertKept(before)
        self.assertEqual(self.n("mkfs") + self.n("sfdisk -q"), [])
        self.assertNotEqual((self.stash / "state").read_text().strip() if (self.stash / "state").exists() else "stashing", "stashed")
        self.assertFalse(self.mark.exists())

    def test_stash_that_does_not_match_the_volume_never_reaches_mkfs(self):
        make_tree(self.fs)
        before = snapshot(self.fs)
        self.flag("corrupt_stash")  # a same-size flipped byte: only the sha256 can see it
        self.run_script()
        self.assertKept(before)
        self.assertEqual(self.n("mkfs") + self.n("sfdisk -q"), [])
        self.assertNotEqual((self.stash / "state").read_text().strip(), "stashed")
        self.assertFalse(self.mark.exists())


class WithFiles(Base):
    def test_files_and_room_grow_and_every_file_comes_back_identical(self):
        files = make_tree(self.fs)
        before = snapshot(self.fs)
        r = self.run_script()
        self.assertEqual(r.returncode, 0, r.stderr + self.log())
        self.assertKept(before)
        for rel, data in files.items():
            self.assertEqual((self.fs / rel).read_bytes(), data, rel)
        self.assertTrue((self.fs / "updates/empty-folder").is_dir())
        self.assertEqual(len(self.n("sfdisk -q")), 1)
        mk = self.n("mkfs")
        self.assertEqual(len(mk), 1)
        # mkfs ran only with a verified stash, in the state that follows `stashed` (the partition already changed)
        self.assertIn("state=partitioned stash=same", mk[0])
        self.assertLess([i for i, c in enumerate(self.calls()) if c.startswith("sfdisk -q")][0],
                        [i for i, c in enumerate(self.calls()) if c.startswith("mkfs")][0])
        self.assertTrue(self.mark.exists())
        self.assertFalse(self.stash.exists(), "the stash is deleted once the restore is verified")

    def test_small_shipped_size_is_also_grown(self):
        self.set_size(SHIPPED_128)
        make_tree(self.fs)
        before = snapshot(self.fs)
        self.run_script()
        self.assertEqual(len(self.n("mkfs")), 1)
        self.assertKept(before)

    def test_already_grown_partition_with_files_is_left_and_marked(self):
        self.set_size(BIG)
        make_tree(self.fs)
        before = snapshot(self.fs)
        self.run_script()
        self.assertKept(before)
        self.assertEqual(self.n("mkfs") + self.n("sfdisk -q"), [])
        self.assertTrue(self.mark.exists())
        self.assertFalse(self.stash.exists())

    def test_no_room_leaves_everything_sets_no_mark_and_tries_again_later(self):
        make_tree(self.fs)
        before = snapshot(self.fs)
        self.set_avail_mib(40)  # used is about 1 MiB: needs used + 64 MiB
        self.run_script()
        self.assert_untouched(before)
        self.assertFalse(self.stash.exists())
        self.assertIn("not enough room", self.log())
        self.set_avail_mib(1000)  # the user freed space: a later boot grows
        self.run_script()
        self.assertKept(before)
        self.assertEqual(len(self.n("mkfs")), 1)
        self.assertTrue(self.mark.exists())

    def test_room_for_the_files_but_not_the_64_mib_margin_is_no_room(self):
        make_tree(self.fs)
        self.set_avail_mib(50)
        self.run_script()
        self.assertEqual(self.n("mkfs"), [])

    def test_a_volume_of_only_empty_folders_keeps_them(self):
        (self.fs / "a/b").mkdir(parents=True)
        (self.fs / "c").mkdir()
        before = snapshot(self.fs)
        self.run_script()
        self.assertKept(before)
        self.assertEqual(len(self.n("mkfs")), 1)

    def test_a_second_boot_after_a_good_grow_does_nothing(self):
        make_tree(self.fs)
        self.run_script()
        n = len(self.n("sfdisk")) + len(self.n("mkfs")) + len(self.n("mount exfat ro"))
        self.run_script()
        self.assertEqual(len(self.n("sfdisk")) + len(self.n("mkfs")) + len(self.n("mount exfat ro")), n)


class PowerCuts(Base):
    CUTS = ["after:stashing", "mid:stashing", "after:stashed", "tool:sfdisk", "after:partitioned", "tool:mkfs", "after:formatted",
            "after:restoring", "mid:restoring", "after:restored"]

    def nothing_lost(self, files):
        """at every moment each original file is on the volume or in the stash, byte for byte"""
        for rel, data in files.items():
            where = [p for p in (self.fs / rel, self.stash / "files" / rel) if p.is_file() and p.read_bytes() == data]
            self.assertTrue(where, f"{rel} is nowhere")

    def test_cut_then_next_boot_finishes_with_every_file(self):
        for cut in self.CUTS:
            with self.subTest(cut=cut):
                shutil.rmtree(self.F / "fs"); (self.F / "fs").mkdir()
                for p in (self.stash, self.mark, self.F / "calls"):
                    shutil.rmtree(p, True) if p.is_dir() else (p.unlink() if p.exists() else None)
                self.set_size(SHIPPED_1G)
                files = make_tree(self.fs)
                before = snapshot(self.fs)
                r = self.run_script(cut=cut)
                self.assertEqual(r.returncode, -signal.SIGKILL, f"{cut}: the cut did not happen\n{r.stderr}\n{self.log()}")
                self.nothing_lost(files)
                self.assertFalse(self.mark.exists())
                r = self.run_script()  # next boot, nothing cut
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertKept(before)
                for rel, data in files.items():
                    self.assertEqual((self.fs / rel).read_bytes(), data, f"{cut}: {rel}")
                self.assertTrue(self.mark.exists(), cut)
                self.assertFalse(self.stash.exists(), cut)
                for m in self.n("mkfs"):
                    self.assertRegex(m, r"state=partitioned stash=(same|emptyfs)", f"{cut}: mkfs without a verified stash")
                self.run_script()
                self.assertKept(before)

    def test_cut_before_the_first_state_write_leaves_an_empty_stash_dir_that_is_ignored(self):
        self.stash.mkdir()
        make_tree(self.fs)
        before = snapshot(self.fs)
        self.run_script()
        self.assertKept(before)
        self.assertTrue(self.mark.exists())
        self.assertEqual(len(self.n("mkfs")), 1)


class Resume(Base):
    def test_stash_that_no_longer_matches_is_never_formatted_over(self):
        files = make_tree(self.fs)
        r = self.run_script(cut="after:stashed")
        self.assertEqual(r.returncode, -signal.SIGKILL)
        victim = self.stash / "files/note.txt"
        victim.write_bytes(b"HELLO\n")  # same size, different bytes (bit rot on /data)
        calls_before = len(self.n("mkfs")) + len(self.n("sfdisk -q"))
        before = snapshot(self.fs)
        self.run_script()
        self.assertEqual(len(self.n("mkfs")) + len(self.n("sfdisk -q")), calls_before)
        self.assertKept(before)
        self.assertTrue(self.stash.exists())
        self.assertFalse(self.mark.exists())
        self.assertIn("stash", self.log())

    def test_missing_stash_file_is_never_formatted_over(self):
        make_tree(self.fs)
        self.run_script(cut="after:stashed")
        (self.stash / "files/note.txt").unlink()
        self.run_script()
        self.assertEqual(self.n("mkfs") + self.n("sfdisk -q"), [])
        self.assertFalse(self.mark.exists())

    def test_unknown_state_touches_nothing(self):
        for junk in ("banana\n", "", "STASHED\n", "stashed extra\n", "../../etc\n"):
            with self.subTest(state=junk):
                shutil.rmtree(self.stash, True)
                shutil.rmtree(self.F / "fs"); (self.F / "fs").mkdir()
                if (self.F / "calls").exists():
                    (self.F / "calls").unlink()
                make_tree(self.fs)
                self.stash.mkdir()
                (self.stash / "state").write_text(junk)
                (self.stash / "files").mkdir()
                (self.stash / "files/keep.txt").write_text("keep")
                before_fs, before_stash = snapshot(self.fs), snapshot(self.stash)
                r = self.run_script()
                self.assertEqual(r.returncode, 0)
                self.assertKept(before_fs)
                self.assertEqual(snapshot(self.stash), before_stash)
                self.assertEqual(self.n("sfdisk -q") + self.n("mkfs"), [])
                self.assertFalse(self.mark.exists())
                self.assertIn("state", self.log())

    def test_unreadable_state_touches_nothing(self):
        make_tree(self.fs)
        self.stash.mkdir()
        (self.stash / "state").mkdir()  # cannot be read as a file
        before = snapshot(self.fs)
        self.run_script()
        self.assertKept(before)
        self.assertEqual(self.n("sfdisk -q") + self.n("mkfs"), [])
        self.assertFalse(self.mark.exists())

    def test_stash_without_a_state_file_touches_nothing(self):
        make_tree(self.fs)
        (self.stash / "files").mkdir(parents=True)
        (self.stash / "files/x").write_text("x")
        before = snapshot(self.fs)
        self.run_script()
        self.assertKept(before)
        self.assertEqual(self.n("sfdisk -q") + self.n("mkfs"), [])
        self.assertTrue((self.stash / "files/x").exists())
        self.assertFalse(self.mark.exists())

    def test_restore_that_does_not_verify_keeps_the_stash(self):
        files = make_tree(self.fs)
        self.run_script(cut="after:formatted")
        # a restore that cannot finish (the volume cannot be mounted) must leave the stash and set no mark
        self.flag("fail_mount")
        self.run_script()
        self.assertTrue((self.stash / "files").is_dir())
        self.assertFalse(self.mark.exists())
        (self.F / "fail_mount").unlink()
        self.run_script()
        for rel, data in files.items():
            self.assertEqual((self.fs / rel).read_bytes(), data)
        self.assertTrue(self.mark.exists())
        self.assertFalse(self.stash.exists())

    def test_a_wrong_file_left_on_the_volume_is_overwritten_from_the_stash_before_the_stash_goes(self):
        files = make_tree(self.fs)
        self.run_script(cut="after:restoring")
        # something went wrong while writing (a file differs): the next run re-copies from the stash, so make the copy lie
        (self.fs / "note.txt").write_bytes(b"WRONG\n")
        self.run_script(cut="after:restored")  # killed right after the verified state: nothing deleted yet
        self.assertTrue((self.stash / "files").is_dir())
        self.run_script()
        for rel, data in files.items():
            self.assertEqual((self.fs / rel).read_bytes(), data)
        self.assertFalse(self.stash.exists())


class Wiring(unittest.TestCase):
    def test_the_card_ships_one_gib_for_games(self):
        a = (REPO / "devices/rgds/card/assemble.sh").read_text()
        self.assertIn("GAMES_M=${GAMES_M:-1024}", a)

    def test_the_unit_may_run_long_on_first_boot(self):
        u = (REPO / "devices/rgds/card/overlay/etc/systemd/system/eternalos-storage.service").read_text()
        self.assertIn("TimeoutStartSec=", u)


if __name__ == "__main__":
    unittest.main()
