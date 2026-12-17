#!/bin/bash
# Clone Vita3K at the pinned commit and apply our patch set. Result: $V3K_HOME/src/v3k-src
set -e
. "$(dirname "$0")/common.sh"
mkdir -p "$V3K_HOME/src"
cd "$V3K_HOME/src"
if [ ! -d v3k-src ]; then
  git clone https://github.com/Vita3K/Vita3K v3k-src
fi
cd v3k-src
git checkout -q "$(cat "$REPO_V3K/PIN")"
git submodule update --init --recursive --depth 1
git -c user.name=eternalos -c user.email=eternalos@example.invalid am "$REPO_V3K"/patches/*.patch
