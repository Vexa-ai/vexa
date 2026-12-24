@AGENTS.md

## Claude Code specifics

Layout: pnpm + turbo monorepo — `meetings/` (the meeting services, gateway, identity, runtime), `brain/` (the state core),
`shared/` (checks, docs), `meetings/clients/dashboard` (Next.js, port 3000, `npm run dev`), `shared/docs/docs` (Mintlify site — the
published law), `shared/docs/calm/` (FINOS CALM model). Licensing is FINOS-gated: new deps must be
Category A (MIT/BSD/Apache); weak-copyleft needs an entry in `shared/docs/licenses/license-exceptions.json`
(ADR-0004) — never add GPL/AGPL.
