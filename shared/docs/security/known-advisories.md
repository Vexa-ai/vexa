# Known advisories — what the CVE scanners are told to accept, and why

The scanners in [`.github/workflows/security.yml`](../../../.github/workflows/security.yml) fail on any
vulnerability that is not listed in an allow file. Each allowed advisory is listed here with the reason and
the date it comes back for review. An entry is removed when the dependency that carries it moves.

## Dependencies (OSV-Scanner)

Allow files: [`osv-scanner.toml`](../../../osv-scanner.toml) (for `pnpm-lock.yaml`, empty today),
[`meetings/identity/osv-scanner.toml`](../../../meetings/identity/osv-scanner.toml),
[`brain/core/api/osv-scanner.toml`](../../../brain/core/api/osv-scanner.toml),
[`brain/shared/deploy/osv-scanner.toml`](../../../brain/shared/deploy/osv-scanner.toml) and
[`meetings/gateway/tests/webhook-signing/osv-scanner.toml`](../../../meetings/gateway/tests/webhook-signing/osv-scanner.toml). OSV-Scanner reads the
file beside each lockfile.

| Advisory | Package | Severity | Why it is accepted | Review by |
|---|---|---|---|---|
| [GHSA-rr9w-vmjp-9cg9](https://osv.dev/GHSA-rr9w-vmjp-9cg9) | `pillow` 13.0.0 (`meetings/identity`, `brain/core/api`, `brain/shared/deploy`, `meetings/gateway/tests/webhook-signing`) | Medium | No fixed release exists. It is in `ImageMath`, which neither service calls: one re-encodes profile photos, the other (listed by its tests and by its image) reads fetched images. The webhook signing tests install the first service and open no image. | 2027-03-31; the tests' entry 2027-01-22 |

Three entries were removed on 2026-12-23, when their advisories had been withdrawn: `sprintf-js`
(GHSA-hp3w-g68c-fv3c), `deepmerge` (GHSA-gcqx-w48m-w2h4) and `braces` (GHSA-vfj7-8cjw-p6xm).

### adm-zip (the advisory the report left open)

[GHSA-vwc7-r8mq-g2x9](https://github.com/advisories/GHSA-vwc7-r8mq-g2x9) (extraction follows destination
symlinks) and six other `adm-zip` advisories are fixed in 0.6.1, published 2026-09-11. The workspace
override in [`pnpm-workspace.yaml`](../../../pnpm-workspace.yaml) now holds `adm-zip` at `^0.6.1`, and no
advisory is open against it. The exposure was narrow in any case: the only consumer is
`onnxruntime-node`'s postinstall, which unpacks the ONNX runtime archive it downloads itself into its own
package directory at install time. No Vexa code imports `adm-zip`, and nothing extracts a user-supplied
archive with it at runtime.

## Dependency review (pull requests)

The dependency review step of [`.github/workflows/fast.yml`](../../../.github/workflows/fast.yml) fails a pull
request that adds a runtime dependency with a HIGH or CRITICAL advisory, or one licensed outside FINOS
Categories A and B (LGPL is Category X there, and in ADR-0004 since 2026-10-10). `gate:licenses` holds its
`allow-licenses` list to the same classifier. Its reviewed exceptions:

- **`typing-extensions`** is PSF-2.0 (its own `license_expression`); GitHub's licence detector reads the
  history section of the PSF licence file and reports GPL-1.0-or-later.
- **`json-schema`** 0.4.0 (the dashboard, through `@ai-sdk/provider`) declares `(AFL-2.1 OR BSD-3-Clause)`
  and is taken under BSD-3-Clause; GitHub's detector reads its licence files as an AND.
- **`psycopg`**, **`psycopg-binary`** and **`psycopg-pool`** are LGPL-3.0-only: the brain's Postgres driver.
  [`license-exceptions.json`](../licenses/license-exceptions.json) admits them for the brain's core image only, until a
  permissively licensed driver replaces them. The review matches by name, whatever the version.
- **`pillow`** is MIT-CMU, a permissive licence that the step's `allow-licenses` does not name.

## Third-party images (Trivy)

Allow file: [`.github/trivy-ignore-third-party.yaml`](../../../.github/trivy-ignore-third-party.yaml), used only for the
third-party images the repository pins ([`shared/checks/release/pinned-images.mjs`](../../checks/release/pinned-images.mjs): every compose
file and Helm chart under `meetings/shared/deploy/`, every tracked Dockerfile's base, `docker run` in `meetings/shared/deploy/` scripts), never for
Vexa's own images. Each entry is a fixed CRITICAL or HIGH advisory inside an upstream image, scoped by
package URL to the package it was found in, and expires on the date it carries. Produced from a Trivy 0.74.0 scan
on 2026-10-10, and every entry was read again on 2026-12-24. All end on 2027-01-22.

| Image | Role | Findings | Why it is accepted |
|---|---|---|---|
| `postgres:17-alpine` | Compose and Helm database | Go standard library inside `gosu`; `krb5-libs`; BusyBox (3 critical, 16 high in all, 2026-12-23) | `gosu` runs once at container start to drop from root before exec'ing postgres and reads no network input. The `krb5` finding is in `kadmind`, which the image does not run; the BusyBox one is `wget` over FTP, which nothing here uses. Clears when Docker rebuilds the image; the digest pin moves with it. |
| `edoburu/pgbouncer` (by digest) | Helm connection pooler | Alpine's OpenSSL (2 high) and BusyBox (1 high) | The OpenSSL findings are in its QUIC, CMS, DANE, AES-GCM-SIV and PEM bundle code; PgBouncer uses it for TLS over TCP only. The BusyBox one is `wget` over FTP. |
| `versity/versitygw:v1.12.0` (by digest) | Object storage | BusyBox (1 high) | `wget` over FTP, which nothing here uses. |
| `alpine:3.22` (by digest) | Base of the brain's pooler and edge | Alpine's OpenSSL (2 high) and BusyBox (1 high) | Both images upgrade Alpine's packages, so they carry neither. |
| `golang:1.27.5-alpine3.25` (by digest) | Compiles one program for the brain's images | BusyBox (1 high) | `wget` over FTP, which nothing here uses. Only the program compiled in it is kept. |
| `livekit/livekit-server:v1.14.1` (by digest) | Calls, off by default | BusyBox (1 high) | `wget` over FTP, which nothing here uses. v1.14.1 replaced v1.13.11 on 2026-12-23: it fixes the two critical and one high `pion/dtls` advisories, and its Alpine no longer has the OpenSSL findings. |
| `mcr.microsoft.com/playwright:v1.56.0-noble` | Base of `vexa-lite` and `vexa-bot` | npm's bundled `tar`, `glob`, `minimatch`, `brace-expansion`, `picomatch`, `sigstore`, `pacote`, `ip-address`; Ubuntu OpenSSL and GnuPG | npm runs only while those images build, and neither keeps it. Moving the base moves the browser the bot joins meetings with, which is a release decision. |
| `fedirz/faster-whisper-server:latest-cpu` (by digest) | Lite `LOCAL_STT`, opt-in | Python and Ubuntu packages, Pillow 10.4.0 among them | The image is no longer maintained upstream (its last CPU build is from 2024-10-01; the project continues as `ghcr.io/speaches-ai/speaches`). Pinned by digest so every install runs the bytes scanned here. speaches is not a drop-in replacement: it configures and loads models differently, and its `0.8.3-cpu` image scanned with more fixed CRITICAL and HIGH findings (45) than this one (19) on 2026-10-22. Replacing the sidecar is a separate change. |
| `node:22-trixie-slim` (by digest) | Base of the dashboard and of the mock-bot CI image | npm's bundled `tar`, `cross-spawn`, `brace-expansion`, `pacote`, `ip-address`, `picomatch`, `sigstore` (digest of 2026-12-19, scanned 2026-12-23) | The dashboard's runtime stage removes npm. The mock bot removes npm once its packages are installed and scans clean. |
| `nginx:alpine-slim` (by digest) | Transcription stack load balancer (`meetings/transcription/deploy`) | BusyBox (1 high) | `wget` over FTP, which nothing here uses. The slim image (core modules only, all `nginx.conf` uses) carries neither `curl` nor `brotli`. |
| `python:3.10-slim` | Base of the operator-built CPU transcription image | `wheel`, `jaraco.context` shipped with the base's packaging tools | Vexa publishes no transcription image; the operator's build inherits them. Our CPU image upgrades Debian's packages and removes the base's own pip, setuptools and wheel. |
| `nvidia/cuda:12.3.2-cudnn9-runtime-ubuntu22.04` | Base of the operator-built GPU transcription image | Ubuntu 22.04 OpenSSL and GnuPG | As above; our GPU image upgrades Ubuntu's packages; moving the CUDA base itself is a separate decision. |

`valkey/valkey` and `python:3.12-slim` (the base of the Python service images; the digest
of 2026-12-19) had no fixed CRITICAL or HIGH finding on 2026-12-23.

### Read on 2026-12-24, accepted until 2027-01-22

Findings newer than the table above. The reason is in each entry of the allow file; in short:

| Image | Findings | Why |
|---|---|---|
| `edoburu/pgbouncer`, `nginx:alpine-slim`, `alpine:3.22`, `livekit/livekit-server` | BusyBox CVE-2026-140044, CVE-2026-38754 | One is in the OpenRC start of BusyBox's `httpd`, which the images do not have; the other needs a crafted variable in a shell script, and the shell runs only the image's own start script. |
| `postgres:17-alpine` | Go standard library in `gosu` (CVE-2026-97044, 97048, 97049, 97053) | `gosu` runs once at the start and opens no connection. |
| `versity/versitygw:v1.12.0` | Go standard library 1.27.4 (CVE-2026-97044, 97048, 97049, 97050, 97053), `golang.org/x/net` CVE-2026-97044 | The gateway has its own HTTP server, uses one of the form parsers within its size limits, decodes JSON only after the request's signature is checked, and calls no outside host. Its port is on `127.0.0.1` and the compose networks. |
| `livekit/livekit-server:v1.14.1` | Go standard library 1.27.4 (CVE-2026-97044, 97048, 97049, 97053), `golang.org/x/net` CVE-2026-97044 | LiveKit's own source calls none of the affected functions on what a caller sends. Its libraries were not traced. |
| `mcr.microsoft.com/playwright:v1.56.0-noble`, `node:22-trixie-slim` | npm's `cross-spawn` CVE-2026-137199, `tar`, `http-cache-semantics` | npm runs only while images are made, and none of the images made from them keeps it. |
| `mcr.microsoft.com/playwright:v1.56.0-noble`, `python:3.10-slim`, `nvidia/cuda:12.3.2-cudnn9-runtime-ubuntu22.04` | Ubuntu and Debian OpenSSL, glibc, dbus, shadow, zlib, zstd, brotli | The images made from them take the publisher's fixes. |
| `fedirz/faster-whisper-server:latest-cpu` | Pillow CVE-2026-128067, Ubuntu apt, glibc, dbus, brotli | The server takes sound only and never runs apt. Its port answers on this machine only. |

The entries that ended on 2026-12-31 were read again on the same day, one by one, and end on 2027-01-22 too: npm's bundled
packages in the Playwright and Node bases, Ubuntu's OpenSSL and GnuPG in the Playwright and CUDA bases, and the Python and Ubuntu
packages of `fedirz/faster-whisper-server`. Lite publishes that server's port on this machine only and switches its web page off.

### Accepted with a change of ours, until 2027-01-22

| Image | Finding | What we do, and what is left |
|---|---|---|
| `fedirz/faster-whisper-server:latest-cpu` | `certifi` CVE-2026-144304 (critical) | Lite runs an image of its own made from it (`meetings/shared/deploy/lite/Dockerfile.stt`) with `certifi` 2026.11.20. The pinned base keeps the finding. |
| `mcr.microsoft.com/playwright:v1.56.0-noble`, `python:3.10-slim`, `nvidia/cuda:12.3.2-cudnn9-runtime-ubuntu22.04` | apt CVE-2026-109518 (high) | Every step of our Dockerfiles that runs apt refuses redirects from its first call (`shared/checks/tree/lock-files.mjs` holds them to it). |
| `livekit/livekit-server:v1.14.1` | Go standard library CVE-2026-97050 (high) | No release has the fix; v1.14.1 is the newest. Only the holder of a call's token reaches the code, and the effect is denial of service. Calls are off by default. |

`valkey/valkey` and `python:3.12-slim` had no fixed CRITICAL or HIGH finding.

## Vexa's own images (Trivy)

Allow file: [`.github/trivy-ignore-vexa.yaml`](../../../.github/trivy-ignore-vexa.yaml), empty today. The `scan` job of
[`release-candidate.yml`](../../../.github/workflows/release-candidate.yml) blocks a stable version on any fixed CRITICAL
or HIGH advisory that is not in it, and only reports on a pre-release.
