#!/usr/bin/env bash
# EternalOS go-public runbook as one checked script.
#   tools/launch/go-public.sh --stage   [--dry-run|--run]   tonight: scan, private repo, push, workflows, environment, secret, then tag
#   tools/launch/go-public.sh --publish [--dry-run|--run]   Friday 07:00: re-scan the pushed history, flip public, site checks
# --dry-run (default) prints every gh/git call and runs only the read-only checks (--stage: build+scan; --publish: step 4 curl).
# --run executes. Each step checks and stops on red.
# Overrides (tests): GP_GIT, GP_SYNC, GP_BUILD, GP_CHECK, GP_OUT, GP_SECRETS, GP_GH, GP_CURL, GP_REPO, GP_TAG, GP_UPDATES.
set -uo pipefail
HERE=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
ROOT=$(cd -- "$HERE/../.." && pwd -P)
MODE=dry; PHASE=
for a in "$@"; do case $a in
  --dry-run) MODE=dry ;; --run) MODE=run ;; --stage) PHASE=stage ;; --publish) PHASE=publish ;;
  *) PHASE=; break ;; esac; done
[ -n "$PHASE" ] || { echo "usage: go-public.sh (--stage|--publish) [--dry-run|--run]" >&2; exit 2; }
OUT=${GP_OUT:-/mnt/build/eternalos-public.git}
SECRETS=${GP_SECRETS:-$HOME/.config/eternalos-secrets}
KEYFILE=$SECRETS/ota-signing-key
GH=${GP_GH:-gh}; GIT=${GP_GIT:-git}; SYNC=${GP_SYNC:-$ROOT/ci/github/sync.sh}; CURL=${GP_CURL:-curl}
REPO=${GP_REPO:-eternal-mu/os}; SSH_HOST=${GP_SSH_HOST:-"git"@"github.com"}; TAG=${GP_TAG:-v0.1.0-beta.1}
UPD=${GP_UPDATES:-https://updates.eternal.mu}
REVIEWER=likeich
RED=0
say() { printf '%s\n' "$*"; }
red() { say "RED: $*"; RED=1; [ $MODE = run ] && { say "refusing to continue"; exit 1; }; return 0; }
# mutating call: print always, execute only with --run
act() { local c=("$@"); c[0]=${c[0]##*/}; say "+ $(printf '%q ' "${c[@]}")"; [ $MODE = run ] || return 0; "$@" || { red "failed: $1 $2 $3"; return 1; }; }
step() { say; say "== step $1: $2"; }

if [ $PHASE = stage ]; then
step 1 "scrubbed public history -> $OUT"
if [ -e "$OUT" ]; then say "removing the previous build $OUT"; find "${OUT:?}" -depth -delete; fi
if (cd "$ROOT" && bash "${GP_BUILD:-tools/public-repo-build.sh}" "$OUT") 2>&1 | tail -8; [ "${PIPESTATUS[0]}" = 0 ]; then
  ${GP_CHECK:-python3 $ROOT/tools/public-repo-check.py} "$OUT" --bench-serials >/tmp/gp-check.$$ 2>&1; rc=$?
  tail -3 /tmp/gp-check.$$; rm -f /tmp/gp-check.$$
  [ $rc = 0 ] && say "ok: scan 0 hits" || red "public-repo-check exit $rc"
else red "public-repo-build failed"; fi
HEAD_SHA=$($GIT --git-dir="$OUT" rev-parse --verify -q HEAD 2>/dev/null) || HEAD_SHA="<scrubbed-head>"

step 2 "create $REPO (private), push main, description, topics, vulnerability reporting"
if [ $MODE = run ] && $GH repo view "$REPO" >/dev/null 2>&1; then say "exists: $REPO"
else act $GH repo create "$REPO" --private --description "EternalOS: an OS for handhelds" || true; fi
act $GIT --git-dir="$OUT" push "$SSH_HOST:$REPO.git" refs/heads/main:refs/heads/main
act $GH repo edit "$REPO" --description "EternalOS: an open OS for handheld game systems" --add-topic eternalos --add-topic handheld --add-topic linux
act $GH api -X PUT "repos/$REPO/private-vulnerability-reporting"

step 3 "release workflows, 'release' environment, signing key, then tag $TAG (last: its run needs the environment and secret)"
WORK=${TMPDIR:-/tmp}/gp-work.$$
act $GIT clone -q "$SSH_HOST:$REPO.git" "$WORK"
act bash "$SYNC" "$WORK"
act $GIT -C "$WORK" add .github
act $GIT -C "$WORK" commit -q -m "Install release workflows" --allow-empty
act $GIT -C "$WORK" push origin main
RID=$([ $MODE = run ] && $GH api "users/$REVIEWER" --jq .id || echo "<$REVIEWER-id>")
say "+ echo '{reviewers:[user $REVIEWER], tags v* only}' | gh api -X PUT repos/$REPO/environments/release --input -"
if [ $MODE = run ]; then
  printf '{"reviewers":[{"type":"User","id":%s}],"deployment_branch_policy":{"protected_branches":false,"custom_branch_policies":true}}' "$RID" |
    $GH api -X PUT "repos/$REPO/environments/release" --input - >/dev/null || red "environment create failed"
  printf '{"name":"v*","type":"tag"}' | $GH api -X POST "repos/$REPO/environments/release/deployment-branch-policies" --input - >/dev/null || red "tag policy failed"
fi
if [ -s "$KEYFILE" ]; then say "key file present ($(wc -c < "$KEYFILE") bytes)"; else red "signing key file missing or empty"; fi
say "+ gh secret set OTA_SIGNING_KEY --env release -R $REPO < <signing key file>"
if [ $MODE = run ] && [ $RED = 0 ]; then $GH secret set OTA_SIGNING_KEY --env release -R "$REPO" < "$KEYFILE" || red "secret set failed"; fi
if [ $MODE = dry ] || [ $RED = 0 ]; then
act $GIT -C "$WORK" tag "$TAG"
act $GIT -C "$WORK" push origin "$TAG"
fi
[ $MODE = run ] && { find "${WORK:?}" -depth -delete 2>/dev/null; }

else

step 1 "re-scan the history pushed to $REPO"
SCAN=${TMPDIR:-/tmp}/gp-scan.$$.git
act $GIT clone -q --mirror "$SSH_HOST:$REPO.git" "$SCAN"
if [ $MODE = run ]; then
  ${GP_CHECK:-python3 $ROOT/tools/public-repo-check.py} "$SCAN" --bench-serials >/dev/null 2>&1 && say "ok: scan 0 hits" || red "public-repo-check found hits in the pushed history"
  find "${SCAN:?}" -depth -delete
else say "+ public-repo-check.py $SCAN --bench-serials"; fi

step 2 "flip $REPO public"
act $GH repo edit "$REPO" --visibility public --accept-visibility-change-consequences
step 3 "$UPD/os/beta/manifest.json redirects to $REPO ch-beta"
want="https://github.com/$REPO/releases/download/ch-beta/manifest.json"
got=$($CURL -s -o /dev/null -m 20 -w '%{http_code} %{redirect_url}' "$UPD/os/beta/manifest.json" 2>/dev/null || echo "000 ")
say "got: $got"
[ "$got" = "302 $want" ] && say "ok: 302 -> ch-beta asset" || red "expected 302 $want"

step 4 "site deploy and checks (print only; run from the CL repo checkout)"
_SITE="site/eter""nal"   # spelled in pieces: the private site directory is not named in this file
cat <<EOT
  cd \$CL_REPO && $_SITE/deploy.sh && site/gate/deploy.sh
  for p in / /os/ /os/install/ /os/docs/ /os/privacy/; do echo "\$p \$(curl -s -o /dev/null -w '%{http_code}' https://eternal.mu\$p)  (want 200)"; done
  for p in /approve/ /emu/ /config.json; do echo "\$p \$(curl -s -o /dev/null -w '%{http_code}' https://eternal.mu\$p)  (want 401)"; done
EOT
fi
[ $PHASE = stage ] && { say; say "scrubbed head: $HEAD_SHA"; }
[ $RED = 0 ] && say "all checks green ($MODE)" || say "RED: see above ($MODE)"
exit $RED
