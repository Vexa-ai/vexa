"""Making a release: what one package will write, worked out from its folder alone."""

from . import ids, refs
from .ids import digest
from .files import GENERATED, served_files
from .later import rights_moved, rights_of_tool, rights_of_type
from .packages import Packages, PrecompileSources, read_alone
from .records import OPERATORS, PACKAGES, records_of
from .release import compile_package
from .release import EVERYONE
