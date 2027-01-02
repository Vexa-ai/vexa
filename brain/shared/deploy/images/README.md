# images

What the images are made of.

- **Concern:** which programs and libraries run a **Brain**, and in exactly which version.
- **Without it:** two machines would run two different Brains, and a library somebody changed on its way to us would be taken unseen.
- **With the others:** the image takes in the code of the **Brain**, and of [run](../run/README.md) what it can do. Compose and the chart of [deploy](../README.md) start it. It is not made when a contract changed and its mark did not.
- **Tried alone:** `imagecheck.sh` of [proofs](../proofs/README.md) makes it and starts it on an empty database. The pooler's is tried by none.

| File | What it is |
|---|---|
| [Dockerfile](Dockerfile) | **the image of the Brain**: one, that makes the database and runs the API |
| [pyproject.toml](pyproject.toml), [uv.lock](uv.lock) | the libraries in it: which we ask for, and all that come with them, each by its version and the sum of its file |
| [pooler.Dockerfile](pooler.Dockerfile) | a second image, PgBouncer and nothing else, which only a cluster with many copies of the API needs |
