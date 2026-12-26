#!/usr/bin/env bash
# One hash for each C++ file Verilator wrote, without the source line numbers,
# which move when a patch adds or removes a line above.
set -euo pipefail
find "$1" -type f \( -name '*.cpp' -o -name '*.h' \) | LC_ALL=C sort | while read -r f; do
  printf '%s %s\n' "$(sed -E 's/(\.svh?"?[:,] ?)[0-9]+/\1/g' "$f" | sha256sum | cut -c1-20)" "$(basename "$f")"
done
