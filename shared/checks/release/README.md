# release

What a release needs, read and checked before anything is pushed: the version, the image names and labels,
the licences and SBOM, the candidate map, and the sign-off. Nothing here enters a Vexa runtime image.

| File | What it holds |
|---|---|
| `version.mjs` | every place that repeats the root `VERSION`; `set X.Y.Z` writes a new one to all of them. A version written anywhere else fails `gate:product-version` |
| `product-version.mjs` | the check behind `gate:product-version`: the version is written in `VERSION` and only where `version.mjs set` writes it |
| `image-names.mjs` | the one place a release image is named, `vexaai/vexa-<service>`. It also knows the `v012-` names that 0.13.3 and earlier carry, for the frozen candidate maps; `tests/image-names.test.mjs` fails any surface that writes an old name outside them |
| `image-sources.mjs` | `gate:image-sources`: every path a Dockerfile copies from its context exists |
| `image-labels.mjs` | every published image names the commit it was made from, its repository and its version, on each platform and read by digest; `release-images.yml` sets the labels and runs it after the push |
| `version-tag.mjs` | a published version tag stays on the image it names: `release-images.yml` asks it before every push of a version tag |
| `stable-needs-map.mjs` | refuses a stable version that has no candidate map while a pre-release of it is on Docker Hub |
| `candidate-image-map.mjs` | validates a frozen candidate map (below) |
| `registry-candidate-validate.mjs` | the images of a candidate are, by digest, those its map names |
| `registry-manifest-alias.mjs` | gives an image already in the registry its release tag, only when its map checks out |
| `dockerhub-tag-audit.mjs` | asks Docker Hub, before a release pushes, whether a tag it wants is already taken |
| `release-checks-gate.mjs` | a commit is released only when its own checks are green: the full run (the commit status `full-run`), `security.yml` and `sign-off.yml` |
| `dco-range.mjs` | the sign-off of every commit of a pull request, with no commit ceiling |
| `release-witness-script.mjs` | writes the witness script for a release from the pull requests merged since the previous tag |
| `release-witness-template.mjs` | scaffolds a release's witness receipt from the same batch |
| `release-witness-gate.mjs` | refuses to promote a release that has neither a person's complete, signed account nor a named run in its place; it asks GitHub that the run is green on the candidate's commit, and that a public page begins by saying no person has tried the version |
| `changelog-collect.mjs` | gathers the per-PR changelog fragments into the changelog at release time |
| `pinned-images.mjs` | every third-party image a deploy surface pins: the list `gate:image-licenses` audits and `security.yml` scans |
| `python-licenses.mjs` | the Python half of `gate:licenses`: every Python package an image installs is licence-classified |
| `npm-locks.mjs` | the npm projects that install from their own `package-lock.json`, outside the pnpm tree |
| `sbom.mjs` | the SPDX 2.3 SBOM of a release |
| `moved-paths.mjs` | makes `shared/docs/moved-paths.md`, the table of old and new paths for someone who keeps a fork, from the renames in the history and the hand list `shared/checks/settings/moved-paths.json`. Without `write` it only checks that every new path exists |

## Candidate maps

`brain-image.yml` publishes the Brain's core image of one commit, `vexaai/vexa-brain:<commit>`, without a release. The
tag is one linux/amd64 image, not an index, and names its commit in its label and in `BRAIN_BUILD`; both are read back with
`image-labels.mjs --single linux/amd64`. A release publishes the same image under its version, for both platforms.

`candidate-image-map.mjs` validates a frozen candidate map (ten images under schema 6, nine under schema 5, twelve images under schema 4 with the
`vexa-` names, twelve under schema 3, eleven under schema 2, ten under schema 1, the last three with the
`v012-` names they were frozen with) and proves
that the source paths copied by each release Dockerfile are tree-identical to
that image's witnessed build source. Root-context images include
`.dockerignore`, because it shapes the bytes Docker receives. A difference is a
new candidate and blocks same-byte stable-tag publication.

When a witnessed candidate needs a repair, the planner permits only a
machine-validated partial path. Today that path is exactly Bot+Lite: the
release workflow uses Docker Hub's authenticated tag API to audit every image
ref from the cancelled prior attempt plus both replacement targets. Only a
conclusive 404 for every ref allows the build graph to start. It builds only
Bot and Lite, disables their shared registry-cache reads, validates Bot against
the frozen candidate stack and Lite on native amd64+arm64, then emits their
immutable identity receipt. Candidate validation reads public refs without
reusing the push account's exhausted pull quota. Any other partial set fails
closed until it has an equivalent artifact-validation path. Stable aliases are
never moved by a replacement-candidate run.

The map records the top-level descriptor plus each selected platform manifest
and image-config digest, so production imageID evidence is compared at the
correct OCI identity layer.

A map cannot exist before the build that publishes the digests it records, so
the freeze build defers its identity check with a notice and a human binds the
packet afterwards. That step is the review, and it is written down in
[`shared/docs/releases/README.md` § Bind, validate, freeze](../../docs/releases/README.md).
`release-candidate-gating.test.mjs` holds both halves in place: the freeze path
may defer, and every promote / stable / already-mapped path still fails closed.
