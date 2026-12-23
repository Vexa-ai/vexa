# photo

A person's photo: which one shows, how it is cleaned, where its bytes live.

| File | Why it exists |
|---|---|
| `cleaning.py` | every stored image is decoded and written again from its pixels alone, so no metadata survives |
| `doors.py` | the routes to a person's photo: their own three, and the two other services call |
| `photos.py` | which photo shows for a person, in what order the sources count, and who may set it |
| `storage.py` | where a person's photo lives: the bytes in the deployment's object store, the row in `person_photos` |
| `tests/` | the tests of this folder |
