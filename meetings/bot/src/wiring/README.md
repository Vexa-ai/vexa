# wiring

Where ports of the orchestrator get their real implementation. Most of it is still in `src/index.ts`.

| File | Why it exists |
|---|---|
| `meeting-backend.ts` | The seam for a meeting backend that is not a page: it joins and captures by itself, and everything after that is the bot's own. |
