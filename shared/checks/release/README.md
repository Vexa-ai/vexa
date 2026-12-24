# Release publication tooling

This directory contains release-time instruments that do not enter any Vexa
runtime image.

`version.mjs` lists every place that repeats the version in the root `VERSION` file, and writes a new one
to all of them (`node shared/checks/release/version.mjs set X.Y.Z`). A version written anywhere else fails
`gate:product-version`.

`image-names.mjs` is the one place a release image is named: `vexaai/vexa-<service>`. v0.13.3 is the
single transition release that also pushes each service image under its old `v012-<service>` repository
name in the same push (one digest); `LEGACY_DUAL_PUSH_ENDS_AFTER` stops it from v0.13.4.
`image-names.test.mjs` fails any surface that still writes an old name outside the frozen records.

`moved-paths.mjs` makes `shared/docs/moved-paths.md`, the table of old and new paths for someone who keeps a fork, from the
renames in the history and the hand list `shared/checks/settings/moved-paths.json`. Without `write` it only checks that every
new path exists.

`stable-needs-map.mjs` stops a stable version that has no candidate map once a pre-release of it is on Docker Hub, before
anything is made or pushed.

`image-labels.mjs` proves that every published image names the commit it was made from, its repository and its
version, on each platform and read by digest. `release-images.yml` sets the labels and runs it after the push; the
file it leaves (`published-images-<version>`) holds the digests in the shape of a candidate map's `images`.

`version-tag.mjs` keeps a published version tag on the image it names: `release-images.yml` asks it before every push of a
version tag, and another image under that tag stops the run.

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
