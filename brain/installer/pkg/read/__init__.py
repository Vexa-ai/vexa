"""Reading: a package's files, taken as text. What each word means is not known here; words/ says it."""

from .folders import files, folders, from_disk, layer_of, layers, name_of, sources
from .limits import cap_conditions, cap_when, core_automations, core_max_conditions
from .line import AUDIENCES_PACKAGE, BASE, RULES_MAX, check_rules, is_package_line, package_line
from .modules import SECTIONS, check_update
from .package import ClassSpec, PackageSpec, load
from .values import (
    Refused, assigned_name, body_lines, call_parts, is_docstring, literal, now_value, once, seeded_literal,
)
