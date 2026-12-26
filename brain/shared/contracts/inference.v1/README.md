# inference.v1 · a model call through the credential broker

The cloud agent (`core/api/agent/model_door.py`) asks for a model call as one person, with the key that person connected. The
credential broker (its `inference.py`) holds the key, what the person agreed to and their budget. It
sends the call and answers with the reply and its cost, or with a reason. The agent never holds a key, names no service and
sends no address: it names a record and a model.

`inference.schema.json` `$defs`: `request`, `response` (one JSON answer with its HTTP status) and `stream` (the lines of a
streamed answer). `golden/` holds examples of each, accepted and refused.

## The request

`POST /own` on the broker's private address, the body `request`, at most 64 KiB, its exact bytes signed as `broker.v1` says
(`Brain-Signature`, and `Brain-Signature-PQ` where it is used). `sent_at` is at most 60 s from the broker's clock, and one
signature is taken once.

| `call` | What it is | Agreed to as | Answer |
|---|---|---|---|
| `messages` | a turn over up to 64 messages of text | live notes | one JSON answer |
| `web_search` | one message, one public web search | web updates | one JSON answer, each finding with its sources |
| `chat` | one message, a reply | chat | a stream when `stream` is true, else one JSON answer |
| `chat_tools` | a turn that may call one tool, `round` turns after the first | Brain mode; with `task`, web updates too | a stream |

- **A check.** Any call with only `job`, `created` and `model` (and, for `chat_tools`, `consent_revision` and `task`) asks
  whether this job may use this model now. It sends nothing to a model and spends nothing. Its answer is `ready`.
- **`created`** is when the person asked for the job. It must be later than their consent to that use and not in the future.
- **`consent_revision`** is the revision of the connection the person agreed on. Another one now is `changed`.
- **`job`** has one budget over all its calls. It is the record's id; for a task it is an id made from the record's id and its
  `submission`, so a task sent again counts afresh. One job has one `web_search`, one `chat` or one first `chat_tools` turn (a
  task counts its turns apart), and one turn of each later `round`; for `messages` one `nonce` is used once. A second is
  `duplicate_request`.
- **`messages` of `chat_tools`** are the first message, then for each round one `tool_use` and its `tool_result` with the same id:
  1 + 2 × `round` entries, at most 256 KiB as sent on. `public_web_search` is offered only in a task. The broker offers it and the
  agent runs it, as a `web_search` call.

## The answer

- **200, JSON:** `{status: ok, answer}`. `usage` is the metered count and its cost in millionths of a US dollar.
- **200, `application/x-ndjson`:** a stream. Each `draft` line holds the whole text so far; the last line is `ok` with the
  answer, or `failed` with a reason. No line after the last.
- **409, or 404 for `not_found`:** `{status: refused, reason}`: it will not succeed as asked.
- **503:** `{status: failed, reason, retry_after}`: it may succeed later. What was reserved stays reserved when the cost is unknown.
- **400, 401, 413, 503 with `detail`:** not read as a call: its shape, its signature, its size, or a broker that is not set up.

A reason is one word of a fixed list. No answer holds the key, the service's own words or its error.

## What the code does that a reader may not expect

- The door takes 64 KiB, `chat_tools` states 256 KiB. The agent sends every character outside ASCII as an escape of six bytes or
  more and up to 16,000 characters for a tool's result, so a turn can meet the door's limit first: 413, with no reason.
- The agent reads a stream's line up to 64 KiB. The broker may send a longer one for a large tool call.
- In a stream a refusal too is `failed`, with no `retry_after`: the reason alone tells the two apart.
- The agent knows some reasons for each call and reads the others as an error with no reason, among them `changed`, `not_found` and
  `duplicate_request` for `messages`; `usage_limit`, `bad_job` and every 404 and 503 for `web_search`; `bad_messages`, `bad_job`,
  `bad_inference`, `too_many` and `usage_busy` for `chat` and `chat_tools`. In a stream it keeps the reason as it came.
- The texts of an answer that is not streamed keep fields the service added, the list may be empty and `stop_reason` null.
- A check takes any `nonce` of up to 64 characters; a paid call takes 32 hex digits only.
- The two tools and the instructions sent with them are fixed in the broker, not in the request.

## Its tests

Each side is held to the examples without the other: `core/api/agent/tests/inference_contract_test.py` and
`../broker/tests/test_inference_contract.py`.
