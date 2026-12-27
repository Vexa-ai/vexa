"""Hands to each folder what it asks of the folders above it, so that no lower folder imports a higher one."""

from core.api import ports
from core.api.connections import above as connections_above
from core.api.records import above as records_above
from core.api.request import above as request_above
from core.api.runs import above as runs_above
from core.api.signin import above as signin_above
from core.api.tools import above as tools_above
from core.api.connections import calls as connections_calls
from core.api.connections import grants as connections_grants
from core.api.connections import hooks as connections_hooks
from core.api.mcp import auth_tokens as mcp_auth_tokens
from core.api.mcp import live_sessions as mcp_live_sessions
from core.api.runs import state as runs_state
from core.api.server import counters as server_counters
from core.api.server import outside as server_outside
from core.api.server import routes as server_routes
from core.api.signin import admit as signin_admit
from core.api.signin import config as signin_config
from core.api.signin import own_delete as signin_own_delete
from core.api.signin import step_up as signin_step_up
from core.api.tools import call as tools_call
from core.api.tools import declared_tools as tools_declared_tools
from core.api.tools import reads as tools_reads
from core.api.tools import session as tools_session
from core.api.tools import tool_list as tools_tool_list


def wire():
    """fill every slot of the above.py files, and name what is outside (ports.py); asked once, before anything is served"""
    ports.use(server_outside.real())
    connections_above.state = runs_state
    records_above.calls = connections_calls
    records_above.hooks = connections_hooks
    records_above.hold = signin_own_delete.hold
    records_above.counters = server_counters
    records_above.admit = signin_admit
    records_above.config = signin_config
    records_above.declared_tools = tools_declared_tools
    records_above.tool_list = tools_tool_list
    request_above.step_up = signin_step_up
    runs_above.declared_tools = tools_declared_tools
    runs_above.tool_call = tools_call
    runs_above.tool_list = tools_tool_list
    runs_above.tool_reads = tools_reads
    runs_above.tool_session = tools_session
    signin_above.calls = connections_calls
    signin_above.grants = connections_grants
    signin_above.hooks = connections_hooks
    signin_above.auth_tokens = mcp_auth_tokens
    tools_above.live_sessions = mcp_live_sessions
    tools_above.routes = server_routes
