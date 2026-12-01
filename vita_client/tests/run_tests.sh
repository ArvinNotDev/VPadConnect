#!/usr/bin/env bash
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
binary="$(mktemp)"
trap 'rm -f "$binary"' EXIT
g++ -std=c++17 -Wall -Wextra -Werror -I"$root/include" "$root/src/input_logic.cpp" "$root/tests/input_logic_test.cpp" -o "$binary"
"$binary"
