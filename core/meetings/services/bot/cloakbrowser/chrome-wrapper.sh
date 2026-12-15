#!/usr/bin/env bash
set -euo pipefail

# CloakBrowser expects ~/.cloakbrowser to be writable (exits 79 otherwise).
mkdir -p "${HOME:-/tmp}/.cloakbrowser"

# Strip flags that leak automation or break restored authenticated profiles:
#   --enable-unsafe-swiftshader : exposes SwiftShader software WebGL renderer
#   --incognito                 : causes Chromium to ignore restored cookies in --user-data-dir
ARGS=()
for arg in "$@"; do
  case "$arg" in
    --enable-unsafe-swiftshader|--incognito) continue ;;
    *) ARGS+=("$arg") ;;
  esac
done

SEED="${CLOAKBROWSER_FINGERPRINT_SEED:-}"
if ! [[ "$SEED" =~ ^[0-9]+$ ]]; then
  SEED=$((10000 + RANDOM % 89999))
fi
exec /opt/cloakbrowser/chrome --fingerprint="$SEED" "${ARGS[@]}"
