"""What this folder asks of the folders above it. `server/wiring.py` hands these in at start; nothing here imports them."""

from typing import Any

calls: Any = None   # connections/calls.py: CFG
hooks: Any = None   # connections/hooks.py: erase_connections, erase_hooks
hold: Any = None   # signin/account_end.py: hold
counters: Any = None   # server/counters.py: gate
admit: Any = None   # signin/admit.py: writes_ok
config: Any = None   # signin/config.py: CFG
declared_tools: Any = None   # tools/declared_tools.py: after_write, grant_ops
tool_list: Any = None   # tools/tool_list.py: tools_written
