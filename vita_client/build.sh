#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
export VITASDK="$(printenv VITASDK || printf '%s' "$HOME/vitasdk")"
export PATH="$VITASDK/bin:$PATH"
BUILD="$ROOT/vita_client/build/release"
mkdir -p "$ROOT/dist"
LOG="$ROOT/dist/VPadConnect-Vita-build.log"
exec > >(tee "$LOG") 2>&1
printf 'VPadConnect Vita Release build: %s\n' "$(date -Is)"
printf 'VitaSDK: %s\n' "$VITASDK"
cmake -S "$ROOT/vita_client" -B "$BUILD" \
  -DCMAKE_TOOLCHAIN_FILE="$VITASDK/share/vita.toolchain.cmake" \
  -DCMAKE_BUILD_TYPE=Release
cmake --build "$BUILD" --clean-first --parallel
cp "$BUILD/VPadConnect-Vita.vpk" "$ROOT/dist/VPadConnect-Vita.vpk"
python3 "$ROOT/vita_client/validate_package.py" --vpk "$ROOT/dist/VPadConnect-Vita.vpk"
SIZE="$(stat -c '%s' "$ROOT/dist/VPadConnect-Vita.vpk")"
SHA="$(sha256sum "$ROOT/dist/VPadConnect-Vita.vpk" | cut -d ' ' -f 1)"
{
  printf 'Application: VPadConnect Vita\nTitle ID: VPCV00001\nBuild type: Release\n'
  printf 'Build time: %s\nVitaSDK: %s\nVPK: %s\nSize bytes: %s\nSHA-256: %s\n' \
    "$(date -Is)" "$VITASDK" "$ROOT/dist/VPadConnect-Vita.vpk" "$SIZE" "$SHA"
} | tee "$ROOT/dist/VPadConnect-Vita-build.txt"
