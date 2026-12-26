# words

What must not stand in a public file.

- `internal-words.mjs`: a machine's name, a private host, a person, a term only its authors understand.
  `../settings/internal-words.allow.json` names the places that may match, each with its reason. More expressions can be
  given from outside the repository.
- `secret-scan.mjs`: no credential in the lines each commit adds (`../settings/secret-scan.allow.json`).
