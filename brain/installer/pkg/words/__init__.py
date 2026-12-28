"""The words: one file for each word a package may say, which reads it and makes the records it stands for."""

from .automation import add_automations, read_runs
from .colors import check_colors, colors_css
from .connection import add_connections
from .creates import check_condition_lists
from .extension import (
    HOME_MAX, JOINED_MAX, KIND, add_contributions, contributions_of, names_of, section_titles_of,
)
from .fields import shape_fields
from .group import add_collections, add_groups, audiences_of, members_of, rights_of
from .link import add_link_names
from .mapping import add_mappings, check_mapped
from .names import (
    Found, collection_key, collection_ref, collection_space, connection_key, dumps, group_key, hyphenated, setup_key, sha256, snake,
)
from .page import check_views
from .part import SEEN_BY_ALL, add, seed
from .readers import READERS, read_package
from .record import add_declarations, add_seeded, public_of
from .screen import components_contract, sidebar
from .tool_record import add_tools
from .type import add_types, type_body, type_chain
from .written_by import guard_behaviour, guarded_kinds
