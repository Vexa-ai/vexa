"""Every word a class of a package may be built on, and what reads it. A word that is not here is refused by name.

The other words of sdk.py (Field, do, links, Package, ...) are never a class's base: they are all the words that have no line here,
so the list of words is written once, in sdk.py."""
from pkg.read import load
from .automation import read_automation_class
from .colors import read_colors_class
from .connection import read_connection_class
from .extension import read_columns_class, read_home_box_class, read_page_part_class
from .fields import read_node_fact, read_shape
from .flow import read_flow_class
from .group import VOCABULARY, read_group_class, read_vocabulary
from .mapping import read_mapping_class
from .record import read_declaration_class, read_seeded_class
from .screen import check_entries, read_component_class, read_entry_class, read_words_class
from .tool import read_tool_class
from .type import read_type_class
from .view import read_view_class

# audiences' (words/group.py audiences_of): who is in them is the core's or the operator's, never a package's


READERS = {
    **{word: read_vocabulary for word in VOCABULARY},
    "Flow": read_flow_class,
    "Connection": read_connection_class,
    "Automation": read_automation_class,
    "Mapping": read_mapping_class,
    "Shape": read_shape,
    "NodeFact": read_node_fact,
    "Tool": read_tool_class,
    "View": read_view_class,
    "Component": read_component_class,
    "Entry": read_entry_class,
    "Columns": read_columns_class,
    "PagePart": read_page_part_class,
    "HomeBox": read_home_box_class,
    "Words": read_words_class,
    "Colors": read_colors_class,
    "Declaration": read_declaration_class,
    "Group": read_group_class,
    "Seeded": read_seeded_class,
    "Node": read_type_class,        # and any other Type: a Type may be built on a Type
    "StepTemplate": None,           # read before every other class (read/templates.py)
}


def read_package(name, files, templates=None, seeded=None):
    """one package as written, every word read by its own reader (read/package.py load)"""
    package = load(name, files, READERS, templates, seeded)
    check_entries(package)
    return package
