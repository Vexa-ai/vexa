# `shared/docs/licenses/` — verbatim upstream licences for baked non-dependency artifacts

`gate:licenses` (ADR-0004) scans the **npm/pip dependency tree**. Artifacts baked into
the images that are *not* dependencies — model weights pulled from a hub at build time —
sit outside it. This directory holds the **verbatim upstream licence text** for each such
artifact, so the copyright + permission notice can travel with the bytes.

Each file here is copied into the image next to the artifact it covers (e.g.
`/opt/hf-cache/LICENSE.pyannote-segmentation-3.0`) and is indexed by the repo-root
[`shared/docs/licenses/THIRD_PARTY_LICENSES.md`](THIRD_PARTY_LICENSES.md) manifest and the per-release SPDX
SBOM ([`shared/checks/sbom.mjs`](../../checks/sbom.mjs)).

| File | Artifact | Licence |
| --- | --- | --- |
| `onnx-community-pyannote-segmentation-3.0.LICENSE.txt` | `onnx-community/pyannote-segmentation-3.0` (mixed-lane diarization weights) | MIT |
| `mediapipe-selfie-segmenter.LICENSE.txt` | MediaPipe selfie segmenter model (`selfie_segmenter.tflite`, the terminal's call background blur), copied beside it as `clients/terminal/vendor/mediapipe/selfie_segmenter.LICENSE.txt` | Apache-2.0 |
| `moby-profiles.LICENSE.txt` | Moby's default seccomp profile, modified and vendored as `meetings/runtime/src/runtime_kernel/seccomp-userns.json` (copied beside it as `seccomp-userns.LICENSE.txt`) | Apache-2.0 |

**Adding an artifact:** drop its verbatim upstream licence here, `COPY` it next to the
artifact in the Dockerfile(s) that bake it, add a row to `shared/docs/licenses/THIRD_PARTY_LICENSES.md`, and (for
a fully-specified licence) register it in `shared/checks/sbom.mjs`.
