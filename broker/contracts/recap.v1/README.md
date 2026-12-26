# recap.v1 · the recap of one call through the credential broker

The core sends the words of one call; the credential broker (`broker/vexa_broker/calls/recap.py`) has a model write the recap, once,
with the operator's own key, and answers with it in a fixed form. It is off until the operator switches it on and names the time from which it works. The caller names no
model, address, instruction or length, and there are no tools. A person's own model key is `inference.v1`, which this leaves as it is.

`recap.schema.json` `$defs`: `request` and `response` (the answer with its HTTP status). `golden/` holds examples of each, accepted
and refused.

## The request

`POST /recap` on the broker's private address, its exact bytes signed as `broker.v1` says (`Brain-Signature`, and
`Brain-Signature-PQ` where it is used). `sent_at` is at most 60 s from the broker's clock. One request
is sent to the model once, also across a restart of the broker: a repeat needs a new `sent_at`.

- **`as`** is the person the call belongs to. The core has checked that they agreed to their calls being recapped: the broker cannot.
- **`job`** is one piece of work. A repeat of it keeps its id. One job is sent to the model at most 3 times in a UTC day.
- **`transcript`** may be written as UTF-8 or with `\u` escapes: the body may hold 6 bytes for each character allowed and 64 KiB more.
- **Wait at least 200 s.** The broker waits for the model up to about 180 s.

## The answer

- **200:** the recap and what it cost, in millionths of a US dollar. `due` is as it was said, not a date.
  `only_if` is the condition a decision depends on, or null: show it with the decision. Every text is one line, without control or
  direction characters, `[[` or the scheme of a web address (`https://example.org` arrives as `example.org`).
- **409, `refused`:** it will not succeed as asked. `usage` is there when tokens were paid for, `retry_after` when a day's tokens are
  used: they are counted anew at midnight UTC.
- **503, `failed`:** it may succeed after `retry_after` seconds.
- **400, 401, 413, 503 with `detail`:** not read as a call: its shape, its signature, its size, or a broker that knows no core.

| Reason | What it says |
|---|---|
| `switched_off` | the operator has not switched recaps on |
| `not_yet` | the operator named no time from which recaps are made, or it has not come |
| `no_key` | the operator's key is not named, missing or not readable |
| `key_refused` | the provider did not take the operator's key. Nobody's recap is sent for 10 minutes, or until the key changes; it uses up no job |
| `too_long` | the transcript has more characters than allowed, or could not be paid for from one person's whole day |
| `person_budget_spent`, `budget_spent` | today's tokens of this person, or of the whole deployment, do not cover the most this call can cost. The person's also after 3 lost answers in a day |
| `job_spent` | this job was sent 3 times today |
| `request_refused` | the provider did not take the request: the operator's settings or account have to change |
| `content_refused` | the model declined what was said in the call. Sending it again does not help |
| `answer_cut` | the recap was longer than the operator allows. Sending it again hardly helps |
| `bad_form` | the model's answer was not in the form. The same job may be sent again |
| `provider_busy` | nothing was charged |
| `no_answer` | sent, then lost: it may have been charged, and stays counted |
| `too_many` | 2 recaps at once for this person, or 4 in all |
| `store_unavailable` | the broker's own database does not answer |

The reasons are for the core and the operator. A person is told only that no recap was made: a budget or a key speaks of others.

## What a reader may not expect

- The broker keeps no transcript and no recap. A job sent again after it succeeded is made, and paid for, again: save it first.
- A budget is taken at one token for each byte before sending and corrected afterwards, so near its end a long call can be refused
  that would have fitted.
- A recap is a model's text made from other people's words. Show it as plain text; never as markup, nor as an instruction to an agent.

## Its tests

`broker/tests/test_recap.py` holds the broker to the examples.
