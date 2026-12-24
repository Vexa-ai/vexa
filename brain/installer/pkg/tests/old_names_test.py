"""Every name the installer's modules had before they were laid out in folders still opens (old_names.py): packages kept elsewhere
import them in their own tests. What a name led to and is no more is not listed. It goes with old_names.py."""
import importlib
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
from pkg import old_names                                               # noqa: E402

HAD = {
    "load":
        "AUDIENCES AUDIENCES_PACKAGE AUTOMATION_MEMBER BASE BOARD_SLOT CORE_GROUP_KEYS CORE_LINKS ClassSpec DATE_KEYS "
        "DECLARATION_KEY ENTRY_READS FACT_KIND HEX HOME_BLOCKS HOME_LIM JOINED_AS JOINED_MAX KEY_MORE "
        "LINK_CODES LIST_NAME MODULE_CLASSES NEEDS PAGE_PART_CALLS PROVIDES PackageSpec READER READERS RULES_MAX RUN_BY Refused "
        "SEED_KEY_TEXT TREE_KEYS TREE_NOT_WORDS VOCABULARY WORDS WORD_MARKS assigned_name body_lines call_parts cap_conditions "
        "cap_when check_audiences check_entries check_imports check_rules core_automations core_max_conditions core_where_problem "
        "expand_keys home_kind_ok home_problem home_where_problem inbox_facts_ok is_docstring is_key_line is_list_line "
        "is_package_line joined_ok key_more key_text literal load now_value read_access read_automation_class read_class "
        "read_colors_class read_columns_class read_component_class read_connection_class read_declaration_class read_entry_class "
        "read_fields_class read_flow_class read_group_class read_import read_keys read_list read_mapping_class read_member "
        "read_meta read_module read_node_fact read_package_line read_page_part_class read_seeded_class read_shape read_templates "
        "read_tool_class read_view_class read_vocabulary read_words_class seeded_literal tree_ok",
    "disk":
        "NUMBERED files folders from_disk layer_of layers name_of sources",
    "seededread":
        "Read Unresolved body_of read read_steps seeded_bodies",
    "declarations":
        "SECTIONS check_section check_update expand_modules expand_relations lower_traversals",
    "templates":
        "Fill OMIT OmitNode REQUIRED TemplateSpec check_template drop_omitted expand expand_class find_template instance is_tool "
        "is_use needs_resolver origin read_template steps_of uses_any",
    "compiler":
        "BARE_ENTRY BROKER BROKER_READS BROKER_RUNS CORE_LINK_WORDS Found GENERATED GUARD_TARGET GUARD_WRITES HEAD_TIMES "
        "HOST_PAGE ICON_SVG INSTALL_WRITES LINKED_NAME_MAX META OPEN_RECORD Packages PrecompileSources SERVED SERVED_TYPES "
        "SPACE_REF VIEW_WORDS_BLOCK VIEW_WORDS_FIELD VIEW_WORDS_FOLLOW VIEW_WORDS_FRAME VIEW_WORDS_PAGE VIEW_WORDS_SECTION "
        "VIEW_WORDS_SHAPES VIEW_WORDS_SLOT VIEW_WORDS_WAITS access_text add add_base_parts add_behaviour add_declarations "
        "add_files add_groups add_link_names add_owns add_seeded add_served add_tools add_types add_view at_written audiences_of "
        "automation_key_of base_value catalog_provider check_colors check_condition_lists check_key check_view_words check_views "
        "collection_key collection_ref collection_space colors_css compile_package connection_key contrast_ratio "
        "creates_missing_required dumps field_spec group_key group_members guard_behaviour guard_tool guarded_kinds hyphenated "
        "icons_of install_only_creates installed_provider keyed_creates kind_field kind_of layer_of_package link_code_of "
        "linked_drawn linked_link_of loosens made_type members_of named_in names_of plural public_of read_finder record_types "
        "seed served_at served_files setup_key setup_version sha256 shape_fields sidebar snake space_group_key steps_of "
        "title_fields type_body type_chain type_finder uses_closure versioned view_words_on views_by_type writers_of writers_text",
    "tools":
        "ALONE_STEPS COMPARISONS FIELD FIELD_NAME Input KEY_WORDS NEVER_LINKED_BY_A_TOOL "
        "OPEN_RECORD_ID OPEN_RECORD_REV OWN_KEY READ_STEPS REFUSED_MAX Step ToolSpec WRITE_OPS WRITE_STEPS arguments_used call_of "
        "calls_of checked_set generic_names guarded held "
        "input_schema is_docstring is_simple_assignment key_path key_word made_here own_tool_key "
        "path_on_open_record read_condition read_input read_key read_keyed read_on read_opens read_own_key read_refused read_step "
        "read_step_shape read_steps read_tool read_when refused_calls snake stranded tool_node translate writes_to_open_record",
    "view":
        "ARRANGE CONN_KEYS GROUP_KEY LIM_MAX PRESSES QUERY_MAX QUERY_NAME TOP TYPE_NAME connection_read mine_read own_read page "
        "projection total_read view",
    "flows":
        "DUE DUE_FIELD FlowSpec KINDS OWN STAGE_FIELD check_flow flow_data flow_fields move_tools moves_of read_flow read_move "
        "read_stage starts",
    "automations":
        "ACCOUNT_KEY ACCOUNT_SCOPE_STUB AutomationSpec BINARY CMP LINES MAPPING_LINES OUTSIDE  "
        "PERIOD_TEXT PLACEHOLDER REF REPEATABLE ROOTS Reader SEALED TRIGGERS UNARY WRITES account_scope alternatives "
        "automation_body check hook_connection interval_of is_period is_period_name key "
        "leaves mapping_body maps_events names_event pattern_refusal period_refusal periods "
        "read_automation read_mapping unmapped",
    "connections":
        "BASE_LINES BODY ConnectionSpec DEFAULT_TIER EVENT_PATH SCHEMA TIERS check_connection connection_body read_connection",
    "components":
        "PROP_TYPES contract page_name read_component read_prop",
    "catalog":
        "CATALOG_BYTES CONTROLS DEPTH ELEMENTS FILE HTML KNOWN Misfit NESTED OTHER_ORIGIN PARTS PATTERN_CHARS SCRIPT STEPS "
        "TEXT_CHARS TYPES esc misfit read unsafe",
    "refs":
        "ACCOUNT CONNECTS CORE_RECORDS ID KEYED KIND KIND_OF LINK_FROM RECORD SLUG core_kinds declared docs link_codes "
        "names nodes references said words",
    "pins":
        "NOBODY PINS REPO UNPACKAGED compare compare_one declared digest main refreshed requests show",
    "viewread":
        "MISSING TIME arrange read seconds sort_key",
}

shut = []
for module, names in HAD.items():
    door = importlib.import_module("pkg." + module)
    shut += ["pkg.%s.%s" % (module, name) for name in names.split() if not hasattr(door, name)]
assert not shut, "no longer opens: " + ", ".join(shut)
assert set(HAD) == set(old_names.MOVED), sorted(set(HAD) ^ set(old_names.MOVED))
print("old_names_test: ok, %d names" % sum(len(names.split()) for names in HAD.values()))
