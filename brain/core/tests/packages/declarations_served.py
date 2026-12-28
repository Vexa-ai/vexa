"""What a setup declares is served while it is in force and gone with it; a key the core does not read is never served (sql/packages/declarations.sql)."""
from lib import *

C = Checks(); B = Brain("core_pkg_declarations")

C.add("an empty brain declares nothing", B.declared(B.ann) == {}, B.declared(B.ann))
C.add("a setup in force declares its key to everyone", went(B.look_then_apply([release("Web", decl="sensor:web")])) and "sensor:web" in B.declared(B.bob))
C.add("a version that drops it: no longer declared",
      went(B.look_then_apply([release("Web", "1.0.1")])) and "sensor:web" not in B.declared(B.bob), B.declared(B.bob))
a = B.look_then_apply([release("Deep", decl="nobody.reads")])
C.add("a key the core does not read is not served", "nobody.reads" not in B.declared(B.bob), (a, B.declared(B.bob)))

finish("declarations_served", C, "what a setup declares is served while it is in force")
