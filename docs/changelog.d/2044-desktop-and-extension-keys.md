- **Desktop listens on this machine only (#2045).** The desktop's gateway (8056) and capture ingest (9099)
  bound every network interface, and neither asks for a key. Both now bind `127.0.0.1`. To reach them from
  another machine, set `VEXA_DESKTOP_HOST=0.0.0.0`. A recorded signal tape can no longer be written outside
  its folder, and a failed write no longer stops the desktop.
- **The browser extension keeps the API key out of its address (#2044).** The key travels in the WebSocket
  subprotocol list, so no access log or proxy log holds it. The voice-note relay takes a key the same way,
  which lets a browser use it. A classic Teams `meetup-join` link gives the extension the same meeting id as
  the server.
