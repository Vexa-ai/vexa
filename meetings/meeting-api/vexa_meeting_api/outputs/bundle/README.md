# bundle

A meeting as one portable file (meeting-bundle.v1): its owner exports it as a zip, and any
deployment imports that zip as a new meeting owned by the importer. This folder is the
contract's one exporter and one importer here; it owns no table and adds no store method.

## Files

| File | Why it exists |
|---|---|
| `__init__.py` | the door |
| `router.py` | the three routes, and the HTTP status of each failure and each refusal code |
| `export.py` | `export_meeting`: owner check, transcript, masters, write the archive |
| `meeting_part.py` | `meeting.json` and `annotations.json`: the meeting as a stranger may be told |
| `transcript_part.py` | `transcript.json`: segments timed from the meeting's start |
| `import_.py` | `import_bundle`: one import as its ordered steps, undone whole on failure |
| `preview.py` | what an import would create, before anything is written |
| `provenance.py` | where an imported meeting came from, and the duplicate check |
| `deployment.py` | `deployment_id`: which deployment exported, without saying where it is |
| `ports.py` | `BundleMeetings`, `Finalize` |
| `errors.py` | one class per export or import failure |
| `archive/` | the file itself: written, read and refused; see its README |
| `meeting-bundle.schema.json` | the contract's schema, held byte-identical to it (`gate:fact-parity`) |

## Routes

| Method | Path | Handler |
|---|---|---|
| POST | `/meetings/import[?dry_run=true]` | `import_meeting` |
| GET | `/meetings/{meeting_id}/export[?media=false]` | `export_meeting_bundle` |
| POST | `/meetings/{meeting_id}/export[?media=false]` | `export_meeting_bundle_with_parts` |

## How it works

- **Export:** owner check through the store's access rules, segments re-timed to seconds from the meeting
  start, each recording's master finalized and read, then `write_bundle` checks every part against the
  schema, hashes it and writes a deterministic zip.
- **Import:** the body is read under a cap, `read_bundle` checks it end to end, a duplicate is looked for by
  `imported_bundle_id`, then a planned row (auto-join off), the recordings under the importer's own prefix,
  the annotations with their provenance, and last the transcript, which completes the row. A failure before
  that removes the row and every object written for it. The workspace and the page are named in the
  preview's `handoff`; the agent service restores them (`POST /agent/meeting/bundle-restore`).

Log events (spans `meetings.bundle.import`, `meetings.bundle.export`): `meeting_bundle_imported`,
`meeting_bundle_exported`, `meeting_bundle_export_failed`, `meeting_bundle_refused`.

Depends on `recordings` (its ports; `finalize_master` is handed in by the app), `transcripts` (segment
normalization, the session uid) and `jsonschema`. The page for users and operators is
`shared/docs/docs/how-to/move-a-meeting.mdx`.
