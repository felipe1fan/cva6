#!/usr/bin/env bash
# Undo one repair. A patch of a submodule only names the commit to go back to.
set -euo pipefail
patch=$1
old=$(sed -n 's/^+Subproject commit //p' "$patch")
if [ -n "$old" ]; then
  path=$(sed -n 's|^+++ b/||p' "$patch")
  git -C "$path" fetch --depth 1 origin "$old"
  git -C "$path" checkout --quiet "$old"
  git -C "$path" submodule update --init --recursive --depth 1
else
  git apply --verbose "$patch"
fi
