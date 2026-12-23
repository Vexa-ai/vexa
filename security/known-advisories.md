# Known advisories — what the CVE scanners are told to accept, and why

The scanners in [`.github/workflows/cve-scanning.yml`](../.github/workflows/cve-scanning.yml) fail on any
vulnerability that is not listed in an allow file. Each allowed advisory is listed here with the reason and
the date it comes back for review. An entry is removed when the dependency that carries it moves.

## Dependencies (OSV-Scanner)

Allow files: [`osv-scanner.toml`](../osv-scanner.toml) (for `pnpm-lock.yaml`),
[`clients/terminal/osv-scanner.toml`](../clients/terminal/osv-scanner.toml),
[`core/identity/services/admin-api/osv-scanner.toml`](../core/identity/services/admin-api/osv-scanner.toml),
[`core/brain/core/api/osv-scanner.toml`](../core/brain/core/api/osv-scanner.toml) and
[`core/brain/deploy/osv-scanner.toml`](../core/brain/deploy/osv-scanner.toml). OSV-Scanner reads the
file beside each lockfile.

| Advisory | Package | Severity | Why it is accepted | Review by |
|---|---|---|---|---|
| [GHSA-238p-pmpm-9mq7](https://osv.dev/GHSA-238p-pmpm-9mq7) | `katex` 0.16.47 | Low | A trust bypass that needs prototype pollution to exist already. Reached through `mermaid` in the terminal's diagram rendering; the fix (0.18.2) is outside mermaid 11's `^0.16` range. | 2026-12-31 |
| [GHSA-rr9w-vmjp-9cg9](https://osv.dev/GHSA-rr9w-vmjp-9cg9) | `pillow` 13.0.0 (`core/identity/services/admin-api`, `core/brain/core/api`, `core/brain/deploy`) | Medium | No fixed release exists. It is in `ImageMath`, which neither service calls: one re-encodes profile photos, the other (listed by its tests and by its image) reads fetched images. | 2027-03-31 |

Three entries were removed on 2026-12-23, when their advisories had been withdrawn: `sprintf-js`
(GHSA-hp3w-g68c-fv3c), `deepmerge` (GHSA-gcqx-w48m-w2h4) and `braces` (GHSA-vfj7-8cjw-p6xm).

### adm-zip (the advisory the report left open)

[GHSA-vwc7-r8mq-g2x9](https://github.com/advisories/GHSA-vwc7-r8mq-g2x9) (extraction follows destination
symlinks) and six other `adm-zip` advisories are fixed in 0.6.1, published 2026-09-11. The workspace
override in [`pnpm-workspace.yaml`](../pnpm-workspace.yaml) now holds `adm-zip` at `^0.6.1`, and no
advisory is open against it. The exposure was narrow in any case: the only consumer is
`onnxruntime-node`'s postinstall, which unpacks the ONNX runtime archive it downloads itself into its own
package directory at install time. No Vexa code imports `adm-zip`, and nothing extracts a user-supplied
archive with it at runtime.

## Dependency review (pull requests)

[`.github/workflows/dependency-review.yml`](../.github/workflows/dependency-review.yml) fails a pull
request that adds a runtime dependency with a HIGH or CRITICAL advisory, or one licensed outside FINOS
Categories A and B (LGPL is Category X there, and in ADR-0004 since 2026-10-10). `gate:licenses` holds its
`allow-licenses` list to the same classifier. Its reviewed exceptions:

- **`typing-extensions`** is PSF-2.0 (its own `license_expression`); GitHub's licence detector reads the
  history section of the PSF licence file and reports GPL-1.0-or-later.
- **libvips behind `sharp`** (`@img/sharp-libvips-*`, and the `@img/sharp-wasm32` / `@img/sharp-win32-*`
  builds that bundle it; LGPL-3.0-or-later, Category X) remains only in
  `services/dashboard/package-lock.json`, the retiring 0.10 dashboard, which this line does not build and
  whose `next/image` uses it. The pnpm tree, and so the bot and Lite, load
  `core/meetings/modules/no-image-backend` instead, and the terminal's npm project loads its byte-identical
  copy (`clients/terminal/no-image-backend`), so neither installs libvips in any stage.
- **`json-schema`** 0.4.0 (the dashboard, through `@ai-sdk/provider`) declares `(AFL-2.1 OR BSD-3-Clause)`
  and is taken under BSD-3-Clause; GitHub's detector reads its licence files as an AND.
- **`robust-predicates`** 3.0.3 (the terminal, through `mermaid` → `d3` → `d3-delaunay` → `delaunator`)
  declares `Unlicense`, which is Category A and on the allow list. GitHub's detector reports
  `LicenseRef-scancode-public-domain AND Unlicense`, the first term read from the Unlicense's own
  public-domain dedication.

## Third-party images (Trivy)

Allow file: [`.github/trivy-ignore-third-party.yaml`](../.github/trivy-ignore-third-party.yaml), used only for the
third-party images the repository pins ([`scripts/pinned-images.mjs`](../scripts/pinned-images.mjs): every compose
file and Helm chart under `deploy/`, every tracked Dockerfile's base, `docker run` in `deploy/` scripts), never for
Vexa's own images. Each entry is a fixed CRITICAL or HIGH advisory inside an upstream image, scoped by
package URL to the package it was found in, and expires on the date it carries. Produced from a Trivy 0.74.0 scan
on 2026-10-10; the entries that expire on 2027-03-31 were read against OSV on 2026-12-23.

| Image | Role | Findings | Why it is accepted |
|---|---|---|---|
| `postgres:17-alpine` | Compose and Helm database | Go standard library inside `gosu`; `krb5-libs`; BusyBox (3 critical, 16 high in all, 2026-12-23) | `gosu` runs once at container start to drop from root before exec'ing postgres and reads no network input. The `krb5` finding is in `kadmind`, which the image does not run; the BusyBox one is `wget` over FTP, which nothing here uses. Clears when Docker rebuilds the image; the digest pin moves with it. |
| `edoburu/pgbouncer` (by digest) | Helm connection pooler | Alpine's OpenSSL (2 high) and BusyBox (1 high) | The OpenSSL findings are in its QUIC, CMS, DANE, AES-GCM-SIV and PEM bundle code; PgBouncer uses it for TLS over TCP only. The BusyBox one is `wget` over FTP. |
| `caddy:2.11.9` (by digest) | Base of the brain's edge | Alpine's OpenSSL (2 high) and BusyBox (1 high) | Caddy is Go and does not load OpenSSL. The edge image upgrades Alpine's packages, so it carries neither. |
| `versity/versitygw:v1.12.0` (by digest) | Object storage | BusyBox (1 high) | `wget` over FTP, which nothing here uses. |
| `alpine:3.22` (by digest) | Base of the brain's pooler | Alpine's OpenSSL (2 high) and BusyBox (1 high) | The pooler image upgrades Alpine's packages, so it carries neither. |
| `livekit/livekit-server:v1.14.1` (by digest) | Calls, off by default | BusyBox (1 high) | `wget` over FTP, which nothing here uses. v1.14.1 replaced v1.13.11 on 2026-12-23: it fixes the two critical and one high `pion/dtls` advisories, and its Alpine no longer has the OpenSSL findings. |
| `mcr.microsoft.com/playwright:v1.56.0-noble` | Base of `vexa-lite` and `vexa-bot` | npm's bundled `tar`, `glob`, `minimatch`, `brace-expansion`, `picomatch`, `sigstore`, `pacote`, `ip-address`; Ubuntu OpenSSL and GnuPG | npm runs only while those images build. Moving the base moves the browser the bot joins meetings with, which is a release decision. |
| `litellm/litellm:v1.103.11` | `llm-shim`, off by default (Compose profile) | Python `filelock` and `dnspython` in LiteLLM's image (2 high) | `dnspython` is used only for e-mail checks and a database the shim does not have. The `filelock` fix is a major version no LiteLLM release scanned on 2026-10-27 takes. v1.104 and later refuse to start without a master key, which this stateless shim does not set (llm-shim/README.md), so the pin stays on the v1.103 line until that is decided. |
| `fedirz/faster-whisper-server:latest-cpu` (by digest) | Lite `LOCAL_STT`, opt-in | Python and Ubuntu packages, Pillow 10.4.0 among them | The image is no longer maintained upstream (its last CPU build is from 2024-10-01; the project continues as `ghcr.io/speaches-ai/speaches`). Pinned by digest so every install runs the bytes scanned here. speaches is not a drop-in replacement: it configures and loads models differently, and its `0.8.3-cpu` image scanned with more fixed CRITICAL and HIGH findings (45) than this one (19) on 2026-10-22. Replacing the sidecar is a separate change. |
| `node:22-trixie-slim` (by digest) | Source of Node and npm in the agent worker; base of the mock-bot CI image | npm's bundled `tar`, `cross-spawn`, `brace-expansion`, `pacote`, `ip-address`, `picomatch`, `sigstore` (digest of 2026-12-19, scanned 2026-12-23) | npm runs while the worker image is built. The mock bot removes npm once its packages are installed and scans clean. |
| `nginx:alpine-slim` (by digest) | Transcription stack load balancer (`deploy/transcription`) | BusyBox (1 high) | `wget` over FTP, which nothing here uses. The slim image (core modules only, all `nginx.conf` uses) carries neither `curl` nor `brotli`. |
| `python:3.10-slim` | Base of the operator-built CPU transcription image | `wheel`, `jaraco.context` shipped with the base's packaging tools | Vexa publishes no transcription image; the operator's build inherits them. Our CPU image upgrades Debian's packages and removes the base's own pip, setuptools and wheel. |
| `nvidia/cuda:12.3.2-cudnn9-runtime-ubuntu22.04` | Base of the operator-built GPU transcription image | Ubuntu 22.04 OpenSSL and GnuPG | As above; our GPU image upgrades Ubuntu's packages; moving the CUDA base itself is a separate decision. |

`valkey/valkey`, `searxng/searxng:2026.10.24-ef0ec03da` and `python:3.12-slim` (the base of the Python service images; the digest
of 2026-12-19) had no fixed CRITICAL or HIGH finding on 2026-12-23.

### Open: fixed upstream, not accepted

Found on 2026-12-23 with Trivy 0.74.0. These are in no allow file, so the image scan fails on them until the pin moves or they
are read and accepted. Each pin is the current digest of its tag.

| Image | Findings | What clears it |
|---|---|---|
| `edoburu/pgbouncer`, `nginx:alpine-slim` | BusyBox CVE-2026-140044 and CVE-2026-38754 (high) | A rebuild by the publisher. |
| `alpine:3.22`, `caddy:2.11.9` | The same two. Our pooler and edge images upgrade BusyBox and do not carry them. | A rebuild by the publisher, for the scan of the base. |
| `livekit/livekit-server:v1.14.1`, `versity/versitygw:v1.12.0` | Go standard library 1.27.4 (the same five) and `golang.org/x/net` CVE-2026-97044; BusyBox CVE-2026-38754 in LiveKit (high) | A release built with Go 1.27.5; both pins are the latest release. |
| `postgres:17-alpine` | Go standard library in `gosu` (CVE-2026-97044, 97048, 97049, 97053) (high) | A rebuild by the publisher. `gosu` reads no network input. |
| `litellm/litellm:v1.103.11` | OpenSSL 4.0.3, glibc 2.44, Node.js 26.13, `pypdf`, `dnspython` CVE-2026-128089 (29 high) | The v1.104 line and its master key: a decision. |
| `mcr.microsoft.com/playwright:v1.56.0-noble` | npm's `cross-spawn` CVE-2026-137199 (critical), `tar`, `http-cache-semantics`; Ubuntu apt, glibc, dbus, shadow, brotli (high) | A newer Playwright, which moves the bot's browser: a decision. `vexa-lite` and `vexa-bot` upgrade Ubuntu's packages; `vexa-bot` also removes npm. |
| `node:22-trixie-slim`, and so `vexa-agent`; `vexa-lite` | npm's `cross-spawn` CVE-2026-137199 (critical, Windows only) and `tar`, `http-cache-semantics` (high) | No npm release carries the fixed `tar` (npm 12.2.3 has 7.5.22). Removing npm from the agent's image takes the command from the agent's shell: a decision. |
| `fedirz/faster-whisper-server:latest-cpu` | `certifi` CVE-2026-144304 (critical), Pillow CVE-2026-128067, Ubuntu apt, glibc, dbus, brotli (high) | Replacing the unmaintained image: a decision. |
| `python:3.10-slim`, `nvidia/cuda:12.3.2-cudnn9-runtime-ubuntu22.04` | Debian and Ubuntu OpenSSL, apt, glibc, shadow, zlib, zstd (high) | A rebuild by the publisher, for the scan of the base; our transcription images upgrade these packages. |
