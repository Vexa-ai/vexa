#!/usr/bin/env bash
set -euo pipefail

# Strip --incognito as a defensive fallback (capture-bridge.ts already omits it for authenticated
# joins). Keep --enable-unsafe-swiftshader so WebGL initializes in GPU-less containers while
# Camouwolf's C++ WebGL patch (0007) spoofs UNMASKED_VENDOR / UNMASKED_RENDERER via CAMOU_CONFIG_1.
ARGS=()
for arg in "$@"; do
  case "$arg" in
    --incognito) continue ;;
    *) ARGS+=("$arg") ;;
  esac
done

# Provide a coherent Linux desktop C++ fingerprint when CAMOU_CONFIG_1 is not supplied by the
# operator (set CAMOUWOLF_PASSTHROUGH=1 to run unconfigured).
if [ -z "${CAMOU_CONFIG_1:-}" ] && [ "${CAMOUWOLF_PASSTHROUGH:-0}" != "1" ]; then
  FARBLE_TOKEN="vexa-${RANDOM}-${RANDOM}"
  export CAMOU_CONFIG_1="{\"navigator.platform\":\"Linux x86_64\",\"navigator.hardwareConcurrency\":8,\"navigator.deviceMemory\":8,\"navigator.maxTouchPoints\":0,\"screen.width\":1920,\"screen.height\":1080,\"screen.availWidth\":1920,\"screen.availHeight\":1040,\"screen.colorDepth\":24,\"screen.pixelDepth\":24,\"webGl:vendor\":\"Google Inc. (Intel)\",\"webGl:renderer\":\"ANGLE (Intel, Mesa Intel(R) UHD Graphics 630 (CFL GT2), OpenGL 4.6)\",\"canvas:farblingToken\":\"${FARBLE_TOKEN}\"}"
fi

exec /opt/camouwolf/camouwolf "${ARGS[@]}"
