- **Zoom X links join (#2109).** An invite link on `zoom-x.de`, such as
  `https://eu02web.zoom-x.de/j/<id>?pwd=…`, now opens in Zoom's web client like a `zoom.us` link. The
  bot used to stay on the link's launcher page for 5 minutes and fail. The MCP server's link parser
  reads these links as Zoom too. A signed-in bot still accepts only the hosts listed under
  [Authenticated bots](/authenticated-bots).
