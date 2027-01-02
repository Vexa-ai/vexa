# api

What the **Brain** is asked over HTTP, and what it answers. Version 2.

- **Concern:** every question to the **Brain** over HTTP.
- **Without it:** whoever writes a page or a program would have to read the code of the server, and would learn of a change when theirs broke.
- **With the others:** the **Brain** itself, `core/api/server`, answers. A page, the **Agent**, the `installer` and any program with a key ask. What an install and a **Job** say there is told in [package](../package/README.md) and [jobs](../jobs/README.md).
- **Tried alone:** each example is held against its form by `shared/checks/examples`. `core/api/server` runs them too. In the place of the **Brain** stands `StandInBrain` of [`shared/stand`](../../stand/README.md). `edge` runs those that are about it. Of those who ask none stands here, so nothing tries that side.

## Anna opens a note

Anna's page asks for the note, and the answer goes through four files:

```
GET /v1/node/<the note>

1  is there such an address, and may a browser come to it?     addresses.json
2  the note, as Anna may see it, with a field for each part    api.schema.json, the form `node`
3  or a no, when Anna may not see it:                          api.schema.json, the form `refusal`
     {"reason": "not_found", "error": "There is no such thing, or it is not yours to see."}
4  both, written out, for the Brain and for what stands in     golden/answers.json
```

The **Brain** answers with these fields and no other. One too many is a fault of ours: it may show what nobody meant to show.

## The files

- [addresses.json](addresses.json): **every address**: by which methods, who may come, how large a request may be, whether it is for the inside only, and the forms of what it takes and gives. An address opens to those it names and to nobody else.
- [api.schema.json](api.schema.json): **those forms**, by name.
- [golden/answers.json](golden/answers.json): **a question and its answer**, for each address that answers in a form.
- [golden/through-edge.json](golden/through-edge.json): **how the Brain knows who comes from outside**: what [edge](../../../edge/README.md) writes, and what the **Brain** makes of it.
- [mcp.schema.json](mcp.schema.json): **the Tools that are always there for an Agent**, and what each takes. No **Tool** of a **Package** may have one of their names.
- [kinds.json](kinds.json): **the Kinds the Brain itself knows**. No **Package** may declare one of them.

## What always holds

- What is not there and what one may not see are one answer.
- A new field stands here first, then in the answer. Whoever calls passes over a field it does not know, so a new one breaks nobody.
- What would break whoever calls is a new version, and the old one stays until nobody asks by it.
- A guest of a **Site** gets a page of it and the answers to its questions, and never a **Node** as others get it: the addresses under `/shared/`.
- What only the **Broker** may ask stands in [broker](../broker/README.md).
- `shared/checks/made` compares this list with the one the server goes by, and with what `edge` closes to the outside and how much it lets through.

## Doors

- What an address takes is JSON in the body. A GET has it in its address: each argument by its name, a list with commas between, a condition as JSON. `in` is the **Group** or **Collection**.
- A no has a word for programs, a sentence for people, and what helps to go on: `{"reason": "changed", "error": "Somebody changed it. Read it again.", "rev": 4}`.
- What touches the keys of somebody, or ends their **Account**, asks a browser that they signed in again just now: 403 `sign_in_again`. For which acts, only the database says: `core_sign_in_first` of [access](../../../core/sql/access/README.md).
- Any address may answer 429 `limit` with `what`: `at_once`: too much of the same **Account**, or of the same place on the network, is going on at one time. Ask again when some of it is done.
- A page that is longer than one answer says `next`, and that text is given back as `after`.
- The body of a **Node** or a **Fact** has at most 64 things inside each other: 400 `invalid` for more.
- `largest` is how many bytes an address takes from whoever shows a login or a key. From anybody else it takes 8000 at the most.
  What is longer is 413 `too_big` with `most`, and goes in parts: several writes, one after another; of an install fewer **Packages** at a time, those first that others stand on.
  A file is no JSON: it goes to `/v1/bytes` as it is, and in no part.
- An address without `takes` or `gives` answers with a page, a file or a stream, or speaks a protocol of others, such as OAuth and MCP. Or it is only for our own pages, and changes with them.

- Every request from outside carries `CF-Connecting-IP`, the address it came from. Edge alone writes it, whatever the caller says; without it a request came from inside. To whoever came from outside an address that is `inside` is 404,
  and by this address the **Brain** counts attempts to sign in. So nothing but edge may hand on to the **Brain** what came from outside.

| Who may come | |
|---|---|
| `anyone` | nobody is asked who they are |
| `browser` | a person, by their login |
| `browser by code` | the same, by a login that a code began |
| `machine` | a program with a key of its own |
| `program` | a program that a person let in |
| `job` | an **Agent**, by the key of the **Job** it took |
| `installer`, `broker` | our own programs, each by its key |
| `agent` | an **Agent** beside the **Brain**, by the key that whoever runs the **Brain** made for it |
