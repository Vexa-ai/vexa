# hot/signed: values that change without a deploy

Reads one signed JSON document from a source and keeps the last good one. [`hot`](../README.md) reads its rollout with it. It
has no settings of its own and knows no storage: a consumer passes the object key, the schema name, the trusted public
keys, a `reader` (a function from key to bytes, or None when there is no such object) and a validator, and owns its own
switch and built-in values.

- `SignedHotFile.current()` — the document, or None. Never raises. Reads at most every 30 s, and again 5 s after a failed
  read ended; a consumer may ask for shorter times (`ttl_s`, `retry_s`). Callers share one read, and it has 3 s in all; then
  they go on with the last good one. A source or database that hangs delays them together, never in turn. At most 4 hung reads are left behind; after that none is started.
- `open_signed()` — the check: a trusted Ed25519 key, a signature over `<schema>\n<payload>`, the schema, an integer `rev`.
- `trusted_keys()` — the trusted key list a consumer builds it from. The bytes come from the consumer's `reader`.

Refused, with the last good document still served: unsigned, changed, signed by another key or for another schema, over
2 MB, refused by the validator, older than a revision already used, or another document under a used revision; and no
document at all once one has been used.
Each kind of failure and of refusal is logged once per run of failures, and each distinct signed document refused once, with
its revision and SHA-256; with no credential and no part of the document beyond its revision, its key id and what the
validator says: a validator must not quote a secret.

## Files

| File | Why it exists |
|---|---|
| `signed_file.py` | `SignedHotFile`: one document, kept fresh; when to read and what serves meanwhile |
| `envelope.py` | the format: size, key, signature, schema, revision |
| `trusted_keys.py` | the public keys a consumer trusts, from one of its settings |
| `revision_floor.py` | a document older than one already used is refused |
| `source_read.py` | one blocking read, on a thread of its own |
| `deadline.py` | `LeftBehind`: a read that nobody waits for past its deadline |
| `refusal_log.py` | what is logged, and how often |
| `errors.py` | `Refused` and every kind of refusal |

## What a consumer must bring


- **A switch of its own, outside the document,** that puts the built-in values back: "off" never needs the source. The last
  good document has no maximum age. It stays in use however long the source is away or holds something refused, so going back to
  the built-in values is always somebody's decision.
- **`last_used`, from storage that survives a restart.** The consumer stores `in_use`, the revision and the SHA-256 of the
  signed bytes, when it has used a document. This module never saves it. Without it, an older document, or another one
  under the same revision, is accepted after a restart. A pair without a hash, `(rev, None)`, is for what was stored before
  there was one: the revision is accepted, and `<event>_not_compared` says once that its contents could not be compared.
  Read `in_use` right after `await current()`, with nothing awaited in between. `last_used` is read once, at the first
  document; a running process then goes by what it has seen itself.
- **An alert on `<event>_stale`.** It is logged once, as an error, when a read has just failed and the last good one is 10
  minutes old (`stale_after_s`); `<event>_fresh` once when it ends. The same document again is a good read. `age_s()` tells
  the seconds since the last good read, but it also grows while nobody asks for the document: no alert on it alone.
- **An answer to a restart while the source is away:** that process starts on the built-in values while the others keep the last
  good document. A consumer that cannot live with that stores the document itself, not only its revision.
- **A validator without side effects:** it runs at every read, also for a document that is then not used.

- Every caller gets the same document: read it, never change it.
- Never sign two documents with the same `rev`: every process that used one refuses the other.

## The format: signed-hot.v1

This is the one description of it. An implementation in another language cites this section and runs
[`signed_hot.vectors.json`](../../../../doubles/signed_hot.vectors.json) in its own tests. A change to the rules below is a
new version.

1. The object is one JSON value, at most 2,000,000 bytes, UTF-8 without a byte order mark: the envelope
   `{"payload": string, "key_id": string, "signature": string}`. White space around it is allowed; other members are ignored.
2. `key_id` names one of the reader's own trusted Ed25519 public keys. The object never brings a key.
3. `signature` is standard base64, with padding and nothing else in it, not even a newline
   (a reader may or may not refuse unused last bits that are not zero). It signs the UTF-8 bytes of
   `<schema>\n<payload>`: the schema the READER expects, one line feed, and the payload exactly as it stands in the envelope.
4. The payload is parsed only after the signature holds. It is a JSON object whose `schema` is that same schema, and whose
   `rev` is a whole number from 0 to 2^53 - 1, written without a fraction or an exponent: `5`, never `5.0` or `5e0`. Many
   parsers hide the difference, so check the text.
5. A `rev` lower than one already used is refused. The newest used one is kept where it survives a restart, with the
   SHA-256 of its signed bytes (rule 3). The same signed bytes again are accepted, also under another trusted key; others
   under a used `rev` are refused. So a signer never gives two documents the same one.
6. JSON is RFC 8259: `NaN` and `Infinity` are refused. Member names are compared exactly, case included. A payload with half
   a surrogate pair in it has no UTF-8 bytes and is refused, never replaced by another character. A signer never writes a member
   twice, a number longer than 17 digits or more than 100 levels: what a reader does with those is its own matter.
7. Whatever is refused, or cannot be read, leaves the last good document in use. With none, the built-in values are.
