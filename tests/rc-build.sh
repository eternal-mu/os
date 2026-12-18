#!/bin/bash
# Test for tools/rc-build.sh (runs anywhere with python3, mksquashfs, mkfs.vfat, xz; no network, no arm64): tests/rc-build.sh
# A fake `gh` records every call and serves downloads from what was uploaded, so the whole publish step (checks, signing, release,
# download back, verification) runs against a tiny fake stage. Covers the guards (bad rc names, shallow work dirs, wrong host,
# missing/corrupt/key-holding stage) and the build plan.
HERE=$(cd "$(dirname "$0")/.." && pwd); RC=$HERE/tools/rc-build.sh; fail=0
ok() { echo "PASS  $*"; }; bad() { echo "FAIL  $*"; fail=1; }
T0=${TMPDIR:-/tmp}; W=$(mktemp -d "${T0%/}/rcb.XXXXXX"); : "${W:?}"; trap 'find "${W:?}" -mindepth 1 -delete; rmdir "$W"' EXIT
export TMPDIR=$W; mkdir -p "$W/bin" "$W/remote" "$W/stage"
cat > "$W/bin/gh" <<'GH'
#!/bin/bash
# fake gh: logs argv; release create/upload copy the named files into $FAKE/remote/<tag>/; download copies them back
echo "$*" >> "$FAKE/gh.log"
case "$1 $2" in
  "release create") t=$3; mkdir -p "$FAKE/remote/$t"; shift 3; while [ $# -gt 0 ]; do [ -f "$1" ] && cp "$1" "$FAKE/remote/$t/"; shift; done;;
  "release upload") t=$3; shift 3; while [ $# -gt 0 ]; do [ -f "$1" ] && cp "$1" "$FAKE/remote/$t/"; shift; done;;
  "release view") [ -d "$FAKE/remote/$3" ] || exit 1; [ -n "$(printf '%s ' "$@" | grep -- --json)" ] && echo "prerelease=true";;
  "release download") t=$3; shift 3; while [ $# -gt 0 ]; do [ "$1" = -D ] && d=$2; shift; done; cp "$FAKE/remote/$t"/* "$d/";;
esac
exit 0
GH
chmod +x "$W/bin/gh"; export FAKE=$W PATH="$W/bin:$PATH"

# --- a fake stage: tiny squashfs system, tiny FAT boot piece, an xz "card" with its checksum
S=$W/stage; mkdir -p "$W/sq"; echo "os" > "$W/sq/os-release"; mksquashfs "$W/sq" "$S/system-arm64.img" -noappend -quiet -no-progress >/dev/null
mkfs.vfat -C "$S/boot-rgds.img" 64 >/dev/null; echo '{"files":[]}' > "$S/eternalos-settings.manifest.json"
head -c 300000 /dev/urandom > "$W/card.raw"; xz -c "$W/card.raw" > "$S/rgds-card-0.1.0-rc0.img.xz"
(cd "$S" && sha256sum rgds-card-0.1.0-rc0.img.xz > rgds-card-0.1.0-rc0.img.xz.sha256 && sha256sum system-arm64.img boot-rgds.img > pieces.sha256)

# --- rc names and wrong host
for a in "" "0.1.0" "../x" "0.1.0-rc" "0.1.0-rc0; ls" "x.1.0-rc0"; do
  "$RC" publish "$a" --stage "$S" --dry-run >/dev/null 2>&1 && bad "accepted rc name '$a'" || ok "refused rc name '$a'"; done
"$RC" build 0.1.0-rc0 >/dev/null 2>"$W/err"; r=$?
[ "$(uname -m)" = arm64 ] || { [ $r != 0 ] && grep -q "arm64 host" "$W/err" && ok "build refuses a non-arm64 host" || bad "build on $(uname -m): exit $r"; }
for d in "/" "/tmp" "$HOME"; do RC_WORK=$d "$RC" build 0.1.0-rc0 --dry-run >/dev/null 2>&1 && bad "accepted work dir '$d'" || ok "refused work dir '$d'"; done
RC_WORK=relative/dir "$RC" build 0.1.0-rc0 --dry-run >/dev/null 2>&1 && bad "accepted a relative work dir" || ok "refused a relative work dir"
RC_STAGE=/ "$RC" build 0.1.0-rc0 --dry-run >/dev/null 2>&1 && bad "accepted stage dir /" || ok "refused stage dir /"

# --- default work dir sits under the Colima mount (~/eternalos/work), not ~/eternalos/rc
out=$(env -u RC_WORK RC_STAGE=$W/out/dflt "$RC" build 0.1.0-rc0 --dry-run 2>&1); case "$out" in *"work $HOME/eternalos/work/rc/0.1.0-rc0,"*) ok "default work dir is under ~/eternalos/work";; *) bad "default work dir: $out";; esac

# --- build plan (dry run)
out=$(RC_WORK=$W/work/rc0 RC_STAGE=$W/out/rc0 "$RC" build 0.1.0-rc0 --dry-run); r=$?
[ $r = 0 ] && ok "build --dry-run exits 0" || bad "build --dry-run exit $r"
want="clean azahar melonds retroarch mupen64plus ppsspp ctrapp ndsapps forwarder firstboot ewdb twilight system card cardimg stage"
[ "$(echo "$out" | sed -n 's/^  step //p' | tr '\n' ' ' | sed 's/ $//')" = "$want" ] && ok "plan lists every step in order" || bad "plan: $out"
[ ! -e "$W/work" ] && ok "dry run created nothing" || bad "dry run created the work dir"
RC_WORK=$W/work/rc0 RC_STAGE=$W/out/rc0 "$RC" build 0.1.0-rc0 --dry-run --steps "card nope" >/dev/null 2>&1 && bad "accepted an unknown step" || ok "unknown step refused"
out=$(RC_WORK=$W/work/rc0 RC_STAGE=$W/out/rc0 "$RC" build 0.1.0-rc0 --dry-run --steps "system card cardimg stage"); [ "$(echo "$out" | grep -c '^  step')" = 4 ] && ok "--steps resumes part-way" || bad "--steps: $out"
cardhalf=$(sed -n '/^    card)/,/^    cardimg)/p' "$RC"); cardimg=$(sed -n '/^    cardimg)/,/^    stage)/p' "$RC")
echo "$cardhalf" | grep -q 'build.sh fetch uboot kernel gpu wsi firmware sources ' && echo "$cardhalf" | grep -q 'source-inputs' && ! echo "$cardhalf" | grep -q 'build.sh assemble' && ok "card = everything before the assembly, and it leaves the source bundle's inputs" || bad "card half"
echo "$cardimg" | grep -q 'build.sh assemble preflight' && ok "cardimg = assemble (xz) + preflight" || bad "cardimg half"

# --- the applet folder of a release build holds both Games carts (the SR-05 mailbox gate serves only carts there; modes.json and the DSi tile point at them)
ndsapps=$(sed -n 's/^    ndsapps) \([^;]*\);;.*$/\1/p' "$RC")
case "$ndsapps" in *"settings-app/nds/build.sh \"\$W/applets\""*"gamescart/build.sh \"\$W/applets\""*) ok "ndsapps builds the Games carts into \$W/applets";; *) bad "ndsapps does not build the Games carts: $ndsapps";; esac
req=$(grep -m1 'for f in azahar-out/azahar' "$RC")
for f in applets/eternalos-games-ds.nds applets/eternalos-games-dsi.nds firstboot/eternalos-firstboot; do case "$req" in *"$f"*) ok "release image requires $f";; *) bad "release image does not require $f";; esac; done
# --- the first-start client (docs/firstboot.md) is built by its own step and handed to the image build on both paths (fulltest.14 shipped without it)
sysstep=$(sed -n '/^    system)/,/^    card)/p' "$RC")
[ "$(printf '%s\n' "$sysstep" | grep -c 'FIRSTBOOT_BIN=')" -ge 2 ] && ok "system step passes FIRSTBOOT_BIN on the CI and builder-VM paths" || bad "system step does not pass FIRSTBOOT_BIN on both paths"
grep -q '^    firstboot) .*firstboot/build.sh' "$RC" && ok "firstboot step runs firstboot/build.sh" || bad "no firstboot build step"

# --- publish dry run: prints the plan, calls gh for nothing, creates nothing
: > "$W/gh.log"
out=$("$RC" publish 0.1.0-rc0 --stage "$S" --dry-run 2>&1); r=$?
[ $r = 0 ] && ok "publish --dry-run exits 0" || { bad "publish --dry-run exit $r"; echo "$out" | tail -15; }
echo "$out" | grep -q "gh release create eternalos-rgds-0.1.0-rc0 .*--prerelease" && ok "dry run plans a prerelease with the rc tag" || bad "no prerelease create line"
echo "$out" | grep -q -- "--title 'EternalOS RG DS 0.1.0 rc0'" && ok "title is EternalOS RG DS 0.1.0 rc0" || bad "title"
echo "$out" | grep -q "rgds-card-0.1.0-rc0.img.xz" && echo "$out" | grep -q "rgds-card-0.1.0-rc0.img.xz.sha256" && ok "plan uploads the card and its sha256" || bad "card assets missing from the plan"
echo "$out" | grep -q -- "--clobber" && ok "plan uploads the manifest" || bad "no manifest upload in the plan"
[ ! -s "$W/gh.log" ] && ok "dry run made no gh call" || bad "dry run called gh: $(cat "$W/gh.log")"
echo "$out" | grep -qiE "nintendo|3ds" && bad "plan names a console" || ok "plan names no console"

# --- the real default TMPDIR is /tmp: the scratch dir under it is fine (a shallow work dir is only refused for build)
: > "$W/gh.log"; TMPDIR=/tmp "$RC" publish 0.1.0-rc0 --stage "$S" --dry-run >/dev/null 2>&1 && ok "publish works with TMPDIR=/tmp" || bad "publish refused a /tmp scratch dir"

# --- publish for real against the fake gh
: > "$W/gh.log"
out=$("$RC" publish 0.1.0-rc0 --stage "$S" 2>&1); r=$?
[ $r = 0 ] && ok "publish exits 0" || { bad "publish exit $r"; echo "$out" | tail -20; }
verbs=$(awk '{print $1" "$2" "$3}' "$W/gh.log" | tr '\n' ';')
case $verbs in "release create eternalos-rgds-0.1.0-rc0;release view eternalos-rgds-0.1.0-rc0;release upload eternalos-rgds-0.1.0-rc0;release download eternalos-rgds-0.1.0-rc0;release view eternalos-rgds-0.1.0-rc0;") ok "gh order: create, view, upload manifest, download back, view";; *) bad "gh order: $verbs";; esac
ls "$W/remote/eternalos-rgds-0.1.0-rc0" | grep -c . | grep -q '^6$' && ok "release holds 6 assets (system, boot, card, card sha256, manifest, manifest sig)" || ls "$W/remote/eternalos-rgds-0.1.0-rc0"
echo "$out" | grep -q "manifest ok (signed by the TEST key)" && ok "downloaded manifest verifies under the test key" || bad "manifest verification line missing"
echo "$out" | grep -q "card asset identical" && ok "downloaded card equals the staged card" || bad "card compare missing"
echo "$out" | grep -q "card sha256: $(cut -d' ' -f1 "$S/rgds-card-0.1.0-rc0.img.xz.sha256")" && ok "report ends with the card sha256" || bad "no card sha256 in the report"
echo "$out" | grep -q "releases/download/eternalos-rgds-0.1.0-rc0/manifest.json" && ok "absolute manifest URL printed" || bad "no manifest URL"

# --- refusals: nothing may reach gh
refuse() { : > "$W/gh.log"; "$RC" publish 0.1.0-rc0 --stage "$1" >"$W/o" 2>&1 && bad "$2: accepted" || { [ ! -s "$W/gh.log" ] && ok "$2: refused, gh never called" || bad "$2: gh was called"; }; }
# --- a stage with the source bundle in parts: every part, SOURCES.sha256 and the README reach the release; a damaged part is refused before gh
M=$W/withsrc; cp -r "$S" "$M"; head -c 90000 /dev/urandom > "$W/src.raw"; tar -cf - -C "$W" src.raw | xz -c > "$W/eternalos-source-0.1.0-rc0.tar.xz"
python3 -I "$HERE/tools/source-release.py" split --archive "$W/eternalos-source-0.1.0-rc0.tar.xz" --version 0.1.0-rc0 --out "$M" --max-part-bytes 40000 >/dev/null && ok "source bundle split into parts" || bad "split failed"
np=$(ls "$M" | grep -c '^eternalos-source-0.1.0-rc0.tar.xz.0'); [ "$np" -ge 3 ] && ok "stage holds $np source parts" || bad "expected >=3 parts, got $np"
: > "$W/gh.log"; find "$W/remote" -mindepth 1 -delete; out=$("$RC" publish 0.1.0-rc0 --stage "$M" 2>&1); r=$?
[ $r = 0 ] && ok "publish with source parts exits 0" || { bad "publish with parts exit $r"; echo "$out" | tail -15; }
R=$W/remote/eternalos-rgds-0.1.0-rc0
[ "$(ls "$R" | grep -c '^eternalos-source-0.1.0-rc0.tar.xz.0')" = "$np" ] && [ -f "$R/SOURCES.sha256" ] && [ -f "$R/eternalos-source-0.1.0-rc0.README.txt" ] && ok "release holds every source part, SOURCES.sha256 and the README" || { bad "source assets missing"; ls "$R"; }
(cd "$R" && sha256sum -c --quiet SOURCES.sha256) && ok "uploaded parts match SOURCES.sha256" || bad "uploaded parts differ"
echo "$out" | grep -q "part(s) ok" && ok "publish verifies the parts" || bad "no parts verification line"
M2=$W/badsrc; cp -r "$M" "$M2"; printf x >> "$M2/eternalos-source-0.1.0-rc0.tar.xz.002"; refuse "$M2" "a corrupted source part"
M3=$W/lostsrc; cp -r "$M" "$M3"; rm "$M3/eternalos-source-0.1.0-rc0.tar.xz.002"; refuse "$M3" "a missing source part"

for f in rgds-card-0.1.0-rc0.img.xz system-arm64.img boot-rgds.img eternalos-settings.manifest.json pieces.sha256; do
  M=$W/m-$f; rm -rf "$M"; cp -r "$S" "$M"; rm "$M/$f"; refuse "$M" "missing $f"; done
M=$W/bad-sha; rm -rf "$M"; cp -r "$S" "$M"; printf 'x' >> "$M/system-arm64.img"; refuse "$M" "system image changed after hashing"
M=$W/bad-card; rm -rf "$M"; cp -r "$S" "$M"; head -c 1000 /dev/urandom > "$M/rgds-card-0.1.0-rc0.img.xz"; (cd "$M" && sha256sum rgds-card-0.1.0-rc0.img.xz > rgds-card-0.1.0-rc0.img.xz.sha256); refuse "$M" "card that is not an xz stream"
M=$W/key-card; rm -rf "$M"; cp -r "$S" "$M"; { head -c 5000 /dev/urandom; printf -- '-----BEGIN OPENSSH PRIVATE KEY-----\nAAAA\n'; } | xz -c > "$M/rgds-card-0.1.0-rc0.img.xz"
(cd "$M" && sha256sum rgds-card-0.1.0-rc0.img.xz > rgds-card-0.1.0-rc0.img.xz.sha256); refuse "$M" "card holding a private key"; grep -q "private key" "$W/o" && ok "  ... and says why" || bad "  ... no reason given"
M=$W/nin; rm -rf "$M" "$W/sq2"; cp -r "$S" "$M"; mkdir -p "$W/sq2/sysdata"; echo k > "$W/sq2/sysdata/aes_keys.txt"; rm "$M/system-arm64.img"; mksquashfs "$W/sq2" "$M/system-arm64.img" -noappend -quiet -no-progress >/dev/null
(cd "$M" && sha256sum system-arm64.img boot-rgds.img > pieces.sha256); refuse "$M" "system image holding a key file"

# --- CI mode (docs/ci.md): --release names a release version, --native builds on this host; check runs the publish checks alone
for v in 0.1.0 0.1.0-beta.2 0.1.0-citest.1 0.0.0-fulltest.1 0.0.0-gatetest.1; do
  RC_WORK=$W/work/r RC_STAGE=$W/out/r "$RC" build "$v" --release --native --dry-run >/dev/null 2>&1 && ok "--release accepts '$v'" || bad "--release refused '$v'"; done
for v in 0.1.0-rc0 0.1 v0.1.0 "0.1.0; ls" 0.1.0-beta; do
  RC_WORK=$W/work/r RC_STAGE=$W/out/r "$RC" build "$v" --release --dry-run >/dev/null 2>&1 && bad "--release accepted '$v'" || ok "--release refused '$v'"; done
# every step the CI jobs run exists, retroarch (the classic-console cores) is one of them, and a made-up step is refused
RC_WORK=$W/work/r RC_STAGE=$W/out/r "$RC" build 0.1.0 --release --native --dry-run --steps "azahar melonds retroarch ppsspp ctrapp ndsapps forwarder firstboot ewdb twilight system card stage" >"$W/o" 2>&1 && grep -q 'step retroarch' "$W/o" && ok "retroarch is a build step" || bad "retroarch step"
RC_WORK=$W/work/r RC_STAGE=$W/out/r "$RC" build 0.1.0 --release --native --dry-run --steps "retroarch nosuchstep" >/dev/null 2>&1 && bad "an unknown step was accepted" || ok "an unknown step is refused"
"$RC" build 0.1.0 --dry-run >/dev/null 2>&1 && bad "a release version passed as an rc without --release" || ok "an rc name still needs the rc form without --release"
R=$W/rel; mkdir -p "$R"; cp -r "$S/." "$R/"; for f in rgds-card-0.1.0-rc0.img.xz rgds-card-0.1.0-rc0.img.xz.sha256; do mv "$R/$f" "$R/${f/0.1.0-rc0/0.1.0-beta.2}"; done
sed -i 's/0.1.0-rc0/0.1.0-beta.2/' "$R/rgds-card-0.1.0-beta.2.img.xz.sha256"
"$RC" check 0.1.0-beta.2 --release --stage "$R" >"$W/o" 2>&1 && ok "check passes a good release stage" || { bad "check on a good stage"; tail -5 "$W/o"; }
"$RC" check 0.1.0-beta.2 --stage "$R" >/dev/null 2>&1 && bad "check without --release took a beta name" || ok "check needs --release for a beta name"
"$RC" check 0.1.0-beta.2 --release --stage "$W/nonexistent" >/dev/null 2>&1 && bad "check on a missing stage" || ok "check refuses a missing stage"
# --- the builder VM must not collide with another session's VM: the cloud-init seed server port is settable, and a system step that pulled no image fails the build
grep -q 'SEED_PORT=${SEED_PORT:-8765}' "$HERE/tools/build-vm.sh" && grep -q 'http.server "$SEED_PORT"' "$HERE/tools/build-vm.sh" && grep -q 'http://10.0.2.2:$SEED_PORT/' "$HERE/tools/build-vm.sh" \
  && ok "build-vm.sh: the seed server port is SEED_PORT (default 8765)" || bad "build-vm.sh hardcodes the seed server port"
grep -q 'system-arm64.img" ] || die' "$RC" && ok "rc-build: the system step dies when no image was pulled" || bad "rc-build: a failed system step is not noticed"
[ $fail = 0 ] && echo "ALL PASS" || echo "FAILED"; exit $fail
