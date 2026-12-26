"""What this folder asks of the folders above it. `server/wiring.py` hands these in at start; nothing here imports them."""

from typing import Any

declared_tools: Any = None   # tools/declared_tools.py: declared
tool_call: Any = None   # tools/call.py: call_tool
tool_list: Any = None   # tools/tool_list.py: tools_list
tool_reads: Any = None   # tools/reads.py: is_read_tool
tool_session: Any = None   # tools/session.py: new_session, open_in_session
