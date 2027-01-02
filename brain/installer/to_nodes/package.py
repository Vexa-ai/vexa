"""One Package as its Nodes. This is all that an install writes, so it is the whole of what a Package does."""
from installer import Refused
from installer.to_nodes.automation import automation_nodes, automations
from installer.to_nodes.connection import connection_nodes, mapping_nodes
from installer.to_nodes.declaration import declaration_nodes
from installer.to_nodes.files import file_nodes
from installer.to_nodes.flow import move_tools
from installer.to_nodes.group import collection_nodes, group_nodes
from installer.to_nodes.kind import kind_node, type_node, whole
from installer.to_nodes.link import link_nodes
from installer.to_nodes.outline import outline_nodes
from installer.to_nodes.setting import setting_nodes
from installer.to_nodes.tool import tool_nodes
from installer.to_nodes.who_writes import node_facts


def to_nodes(names, drawn, added):
    """[{name, body, links, rights ..}], in the order they are written: first who and where, then what can exist, then what is done with it. `drawn`:
    {Kind: what stands of its pages in its Type}, `added`: the Nodes its pages are beside, both from pages/, which stands above and leans on this"""
    names.refuse_lost_marks()
    kinds, does = [whole(names.name_of(word), names, word.where) for word in names.package.of("Kind")], automations(names)
    moves = [(tool, one.flow) for one in kinds if one.flow for tool in move_tools(one.flow, one.word.name, one.fields)]
    nodes = [*group_nodes(names), *collection_nodes(names),
             *link_nodes(names), *node_facts(names), *(kind_node(one, names) for one in kinds),
             *(type_node(one, names, drawn.get(one.word.name, {})) for one in kinds), *setting_nodes(names),
             *tool_nodes(names, moves), *mapping_nodes(names), *connection_nodes(names, does), *automation_nodes(names, does),
             *file_nodes(names), *declaration_nodes(names), *outline_nodes(names), *added]
    if not nodes: raise Refused("miswritten", "%s brings nothing" % names.package.name, "package.py")
    return each_once(nodes)


def each_once(nodes):
    seen = {}
    for node in nodes:
        if node["name"] in seen: raise Refused("miswritten", "a %s and a %s have the one name %s" % (seen[node["name"]], node["body"]["kind"], node["name"]), "package.py")
        seen[node["name"]] = node["body"]["kind"]
    return nodes
