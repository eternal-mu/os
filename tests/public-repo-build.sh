#!/usr/bin/env bash
set -euo pipefail

root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
scratch=$(mktemp -d)
trap 'find "${scratch:?}" -depth -delete' EXIT
umask 077
export HOME="$scratch/home"
mkdir -p "$HOME/.config/eternalos-secrets"
rules="$HOME/.config/eternalos-secrets/history-replace.txt"
source="$scratch/source"
origin="$scratch/origin.git"
caller="$scratch/caller"

git init -q -b main "$source"
git -C "$source" config user.name "Rehearsal Fixture"
git -C "$source" config user.email "fixture@users.noreply.github.com"
serial=SYNTHETIC-DEVICE-SERIAL-416
printf '%s\n' "$serial" > "$source/device.txt"
printf '%s==>DEVICE-SERIAL\n' "$serial" > "$rules"
git -C "$source" add device.txt
git -C "$source" commit -qm 'Add device notes'
printf 'updated %s\n' "$serial" > "$source/device.txt"
git -C "$source" commit -qam 'Update device notes'
git -C "$source" tag private-tag
git -C "$source" switch -qc private-branch
printf 'secret%s"%s"\n' = fakevalue1234 > "$source/private.txt"
git -C "$source" add private.txt
git -C "$source" commit -qm 'Add private branch fixture'
git -C "$source" switch -q main
git clone -q --bare "$source" "$origin"
git init -q "$caller"
git -C "$caller" remote add origin "$origin"

build() {
    (cd "$caller" && bash "$root/tools/public-repo-build.sh" "$1") > "$scratch/build.log" 2>&1
}

reject() {
    if build "$1"; then
        printf 'Unexpected successful build for %s\n' "$2" >&2
        exit 1
    fi
    if ! grep -Fq "$2" "$scratch/build.log"; then
        cat "$scratch/build.log" >&2
        exit 1
    fi
    test ! -e "$1"
}

assert_clean_build() {
    local out=$1 commit contents
    if ! build "$out"; then
        cat "$scratch/build.log" >&2
        exit 1
    fi
    test "$(git -C "$out" rev-list --count main)" = 2
    test "$(git -C "$out" for-each-ref --format='%(refname)')" = refs/heads/main
    test "$(git -C "$out" config --get core.bare)" = true
    test -z "$(git -C "$out" remote)"
    test "$(git -C "$out" log --format='%an <%ae>' main)" = "$(git -C "$source" log --format='%an <%ae>' main)"
    for commit in $(git -C "$out" rev-list main); do
        contents=$(git -C "$out" show "$commit:device.txt")
        [[ "$contents" == *DEVICE-SERIAL && "$contents" != *"$serial"* ]]
    done
    local original_blob
    original_blob=$(git -C "$source" rev-parse main:device.txt)
    ! git -C "$out" cat-file -e "$original_blob" 2>/dev/null
}

assert_clean_build "$scratch/clean.git"

# Hide filter-repo even on hosts where Git can find it in its built-in exec path.
export ETERNALOS_TEST_REAL_GIT
ETERNALOS_TEST_REAL_GIT=$(command -v git)
mkdir "$scratch/bin"
cat > "$scratch/bin/git" <<'SH'
#!/usr/bin/env bash
if [[ ${1-} == filter-repo ]]; then
    exit 1
fi
exec "$ETERNALOS_TEST_REAL_GIT" "$@"
SH
chmod +x "$scratch/bin/git"
(export PATH="$scratch/bin:$PATH"; assert_clean_build "$scratch/fallback.git")

git -C "$source" checkout private-branch -- private.txt
git -C "$source" commit -qm 'Accidentally add fixture to main'
git -C "$source" push -q "$origin" main
reject "$scratch/secret-tip.git" 'password tree'
git -C "$source" rm -q private.txt
git -C "$source" commit -qm 'Remove fixture from the current tree'
git -C "$source" push -q "$origin" main
reject "$scratch/secret.git" 'password history'

: > "$rules"
reject "$scratch/empty.git" 'replacement file is missing or empty'
rm -- "$rules"
reject "$scratch/missing.git" 'replacement file is missing or empty'
printf 'Public repo build tests passed\n'
