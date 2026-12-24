# archive

The meeting-bundle.v1 file itself: a zip with a manifest, written the same way every time and refused at the
first thing that does not fit. Bytes in, bytes or a parsed bundle out; it knows no store, no storage and no HTTP.

| File | Why it exists |
|---|---|
| `__init__.py` | the door |
| `write.py` | a meeting to an archive |
| `read.py` | an archive to a parsed bundle, checked end to end |
| `entries.py` | opening a zip safely: names, kinds, sizes |
| `intake.py` | taking an upload in: its size, and how many at once |
| `conform.py` | a part against the contract's schema |
| `parts.py` | what a bundle holds |
| `text.py` | text a bundle may carry, with join and invite tokens removed |
| `limits.py` | the caps |
| `refusal.py` | one refusal, one contract code |

The contract keeps the same code as one file, `meetings/shared/contracts/meeting-bundle.v1/bundle_codec.py`, which
the agent service carries whole. `tests/test_bundle_contract.py` holds the two to the same code, piece by piece.
