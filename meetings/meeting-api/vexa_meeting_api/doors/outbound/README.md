# outbound

One place decides what text may leave the service: in an answer, a webhook or a log line.

## Why it exists

A credential or a private link must never leak through free text. If every group masked its own text, one of
them would forget. So all text passes here: credentials are masked, and a failure is told as one of a fixed
set of sentences. This folder imports no group of the service.

## The tree

```
doors/outbound/
  README.md              this page
  __init__.py            the door
  text_mask.py           mask: credentials in free text are masked, in ordered steps
  meeting_url.py         a meeting link without its passcode, before it is stored, logged or answered
  credential_names.py    which names say the value beside them is a credential
  runtime_fault.py       a failed Runtime call as one fixed sentence per kind, and as log fields
  speech_fault.py        a meeting's transcription faults as fixed sentences and counts
  stored_text.py         free text on a meeting row as it is shown, within a reading budget
  workspace_roles.py     a person's role in a workspace, asked of identity
```

## Tests

`tests/` proves that no credential of any known shape is shown, that ordinary text stays as it is, and that
reading stays bounded for a very long text.
