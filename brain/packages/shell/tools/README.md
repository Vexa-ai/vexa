# shell/tools

| File | What |
|---|---|
| `pin.py` | the Shell's tools, kept on a person's own Pins: Pin, Unpin, MovePin, SwitchGroup, SetWorkspacePackages, SetUse, NameWorkspace, SetTheme; and PanelNow and ShowInPanel, between a chat and the open panel |
| `catalog_gen.py` | writes `ui/catalog.js` and `CATALOG.md` from `view.catalog.json`; run by hand, not part of the package |
| `save_calls.json` | read by `catalog_gen.py`: the connection calls a saved name for the person's bot may go to |
