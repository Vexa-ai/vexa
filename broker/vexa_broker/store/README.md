# store: where the keys rest.

The rest of the broker puts a record under a name and gets it back. That it is encrypted, and where it lies, is known only here. The keys are never in the repository: they are on the broker's own disk, and the key that opens them comes from outside and is never written there.

| File | What it holds |
|---|---|
| `port.py` | what the rest sees: put, get, delete; two versions are kept |
| `encrypted_file.py` | the usual place: an encrypted file on the broker's own disk |
| `openbao.py` | the other place: a separate store for secrets, for those who already run one |
| `metadata.py` | what the broker remembers besides keys: its tables, and which accounts, hooks and audit lines there are |
