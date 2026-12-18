#!/usr/bin/env bash
set -euo pipefail
umask 077

fail() {
    printf 'public-repo-build: %s\n' "$1" >&2
    exit 1
}

[[ $# == 1 && -n "$1" ]] || fail 'usage: tools/public-repo-build.sh <out.git>'
tools=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
rules="$HOME/.config/eternalos-secrets/history-replace.txt"
[[ -f "$rules" && -r "$rules" && -s "$rules" ]] || fail 'replacement file is missing or empty'
drops="$HOME/.config/eternalos-secrets/history-drop-paths.txt"
[[ -f "$drops" && -r "$drops" && -s "$drops" ]] || fail 'drop list is missing or empty'
process="$HOME/.config/eternalos-secrets/process-terms.txt"
[[ -f "$process" && -r "$process" && -s "$process" ]] || fail 'process terms file is missing or empty'
process_replace="$HOME/.config/eternalos-secrets/process-replace.txt"   # optional REGEX==>REPLACEMENT rewrites, run before the terms are deleted
if [[ -e "$process_replace" ]]; then
    [[ -f "$process_replace" && -r "$process_replace" ]] || fail 'process rewrite file is unreadable'
else
    process_replace=
fi
python3 "$tools/public-repo-build-support.py" drops "$drops" > /dev/null 2>&1 ||
    fail 'drop list must contain relative literal paths'
python3 "$tools/public-repo-build-support.py" process-terms "$process" ${process_replace:+"$process_replace"} > /dev/null 2>&1 ||
    fail 'process terms must be one regex per line, rewrites REGEX==>REPLACEMENT'
python3 "$tools/public-repo-build-support.py" rename-table - > /dev/null 2>&1 ||
    fail 'rename table (tools/rename-ids.py) is missing or unreadable'
origin=$(git remote get-url origin 2>/dev/null) || fail 'cannot resolve origin from the current repository'
parent=$(cd -- "$(dirname -- "$1")" && pwd -P) || fail 'output parent must exist'
out="$parent/$(basename -- "$1")"
[[ ! -e "$out" && ! -L "$out" ]] || fail 'output already exists'

stage=$(mktemp -d "$parent/.public-repo-build.XXXXXX")
trap 'find "${stage:?}" -depth -delete' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
cp -- "$process" "$stage/process-terms" && { [[ -z "$process_replace" ]] || cp -- "$process_replace" "$stage/process-replace"; } ||
    fail 'could not read the process files'
if ! cp -- "$rules" "$stage/rules" ||
    ! python3 "$tools/public-repo-build-support.py" terms "$stage/rules" > "$stage/terms.json" 2>/dev/null; then
    fail 'replacement file must contain nonempty literal OLD==>NEW rules'
fi

# Use the transport even for a local origin, which could contain unrelated objects.
source="$stage/source.git"
git clone --quiet --mirror --single-branch --branch main --no-tags --no-local -- \
    "$origin" "$source" > "$stage/git.log" 2>&1 || fail 'could not clone main from origin'
[[ $(git -C "$source" rev-parse --is-shallow-repository) == false ]] ||
    fail 'origin supplied shallow history'
source_head=$(git -C "$source" rev-parse HEAD)
source_count=$(git -C "$source" rev-list --count HEAD)
if git filter-repo --version >/dev/null 2>&1; then
    # Callbacks, not --replace-text: the literal OLD==>NEW rules and then the rename table run in one fixed order
    # over every blob, path and message (rules are read once per run).
    export ETERNALOS_BUILD_SUPPORT="$tools/public-repo-build-support.py"
    export ETERNALOS_BUILD_RULES="$stage/rules" ETERNALOS_BUILD_PROCESS_TERMS="$stage/process-terms"
    [[ -z "$process_replace" ]] || export ETERNALOS_BUILD_PROCESS_REPLACE="$stage/process-replace"
    loader='import importlib.util, os
s = globals().get("_s")
if s is None:
    spec = importlib.util.spec_from_file_location("pubsupport", os.environ["ETERNALOS_BUILD_SUPPORT"])
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    s = globals()["_s"] = m.Scrubber.from_env()
'
    git -C "$source" filter-repo --paths-from-file "$drops" --invert-paths \
        --blob-callback "${loader}blob.data = s.blob(blob.data)" \
        --message-callback "${loader}return s.message(message)" \
        --name-callback "${loader}return s.ident(name)" --email-callback "${loader}return s.ident(email)" \
        --filename-callback "${loader}return None if filename is None else s.path(filename)" \
        --prune-empty never --prune-degenerate never > "$stage/git.log" 2>&1 ||
        fail 'git filter-repo could not rewrite main'
else
    export ETERNALOS_BUILD_SUPPORT="$tools/public-repo-build-support.py"
    export ETERNALOS_BUILD_RULES="$stage/rules" ETERNALOS_BUILD_PROCESS_TERMS="$stage/process-terms"
    [[ -z "$process_replace" ]] || export ETERNALOS_BUILD_PROCESS_REPLACE="$stage/process-replace"
    export ETERNALOS_BUILD_DROPS="$drops"
    export ETERNALOS_BUILD_BLOB_CACHE="$stage/blob-cache"
    mkdir -- "$ETERNALOS_BUILD_BLOB_CACHE"
    # filter-branch expands the paths in its own filter shell.
    # shellcheck disable=SC2016
    FILTER_BRANCH_SQUELCH_WARNING=1 git -C "$source" filter-branch \
        --index-filter 'python3 "$ETERNALOS_BUILD_SUPPORT" rewrite-index "$ETERNALOS_BUILD_RULES" "$ETERNALOS_BUILD_DROPS"' \
        --msg-filter 'python3 "$ETERNALOS_BUILD_SUPPORT" rewrite-message "$ETERNALOS_BUILD_RULES"' \
        --env-filter 'eval "$(python3 "$ETERNALOS_BUILD_SUPPORT" rewrite-env)"' \
        -- refs/heads/main > "$stage/git.log" 2>&1 || fail 'git filter-branch could not rewrite main'
fi

# A fresh transport clone excludes rewrite metadata, backup refs, and replaced objects.
result="$stage/result.git"
git clone --quiet --mirror --single-branch --branch main --no-tags --no-local -- \
    "$source" "$result" > "$stage/git.log" 2>&1 || fail 'could not create the scrubbed bare repository'
git -C "$result" config --remove-section remote.origin
[[ $(git -C "$result" for-each-ref --format='%(refname)') == refs/heads/main ]] ||
    fail 'the output must contain only refs/heads/main'
count=$(git -C "$result" rev-list --count HEAD)
[[ "$count" == "$source_count" ]] || fail 'the rewrite changed the commit count'

status=0
python3 "$tools/public-repo-build-support.py" old-names "$result" > "$stage/old-names.txt" 2>/dev/null || status=$?
cat -- "$stage/old-names.txt"
(( status == 0 )) || fail 'old name left in the scrubbed history (contents, paths or messages)'
python3 "$tools/public-repo-check.py" "$result" --json --bench-serials --terms "$stage/terms.json" --process-terms "$stage/process-terms" \
    > "$stage/hits.json" 2> "$stage/check.log" || status=$?
(( status <= 1 )) || fail 'public repo check could not complete'
python3 "$tools/public-repo-build-support.py" report "$stage/hits.json" 2>/dev/null ||
    fail 'could not read the public repo check results'
(( status == 0 )) || fail 'public repo check refused the scrubbed history'

head=$(git -C "$result" rev-parse HEAD)
size=$(du -sh -- "$result")
mv -T -n -- "$result" "$out"
[[ ! -e "$result" ]] || fail 'output already exists'
printf 'Source head %s\nCommits %s\nHead %s\nSize %s\n' "$source_head" "$count" "$head" "${size%%$'\t'*}"
