# Shared paths. Everything here is private: the source tree, the build and the data dirs
# (which hold the installed firmware) live under $V3K_HOME and must never be committed.
V3K_HOME=${V3K_HOME:-$HOME/private/vita-spike}
V3K_FW_DIR=${V3K_FW_DIR:-$HOME/private/psp-vita}   # holds the user's own PSVUPDAT.PUP / PSP2UPDAT.PUP
REPO_V3K=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
V3K_BIN=/w/src/v3k-src/build/linux-ninja-clang/bin/Release
