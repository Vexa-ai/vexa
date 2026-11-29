# scripts

`check-isolation.js` — the brick's boundary (gate:isolation): `src/` imports only node built-ins (fs, path, os, readline, url) and its own files, reads one environment variable (`VEXA_SANDBOX_FILE`), names no owner credential store, and `package.json` declares no dependencies.
