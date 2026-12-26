# meeting-status-ws seam

Proof harness for the meeting status websocket seam between meeting-api and the Gateway: the status frame that meeting-api publishes
reaches a socket unchanged. Both run in one process over stand-ins. Run from this folder: `uv run pytest -q`.
