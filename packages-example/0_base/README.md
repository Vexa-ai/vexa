# Base

The words every package shares, and nothing a single package could keep to itself.

- **Links**: `WorksAt`, `About`, `Attended`, `With`, `Supersedes`, `PartOf`, `Filed`.
- **Audiences**: `ThePerson`, `TheGroup`, `SharedWith`, `Everyone`.
- **`Named`**: a record with a name; most types extend it.
- **`Installed` and `Packages`**: the record each install leaves, which is how the page learns what is installed.

The installer looks for `Installed`, `Packages`, `Substrate` and `Supersedes` by name. Do not rename them.
