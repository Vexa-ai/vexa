"""The names that tests, packages' own among them, and shared/checks/gates/livepkgs.py still import the installer by, each a door to where the thing is now.

`from pkg.compiler import compile_package` goes on working: `pkg.compiler` is made on the spot, and looks each name up in the
files listed for it. The installer itself uses none of these names; `__init__.py` only sets the doors up. The file goes with the last
test that uses one."""
import importlib
import sys
import types

MOVED = {
    "load": "words.readers read.values read.line read.limits read.package words.group words.fields words.screen words.extension "
            "words.record words.colors words.tool words.view words.flow words.connection words.automation words.mapping",
    "disk": "read.folders",
    "seededread": "read.values",
    "declarations": "read.modules",
    "templates": "read.templates",
    "compiler": "release.release release.packages release.files release.refs words.names words.part words.type words.page words.link "
                "words.group words.fields words.record words.written_by words.creates words.connection words.tool_record "
                "words.screen words.colors read.limits read.line read.values",
    "tools": "words.tool words.tool_record words.names",
    "view": "words.view",
    "flows": "words.flow",
    "automations": "words.automation words.mapping words.connection",
    "connections": "words.connection",
    "components": "words.screen",
    "catalog": "words.catalog words.contract",
    "refs": "release.refs",
    "pins": "outside_list",
    "viewread": "doubles.page_reader",
}
RENAMED = {("components", "contract"): "components_contract",
           ("load", "load"): "read_package", ("compiler", "names_of"): "unique_names", ("seededread", "read"): "with_seeded",
           ("seededread", "read_steps"): "steps_with_seeded", ("seededread", "Read"): "SeededFields"}


class Door(types.ModuleType):
    def __getattr__(self, name):
        old = self.__name__.rpartition(".")[2]
        for place in MOVED[old].split():
            module = importlib.import_module(place if place.startswith("doubles.") else "pkg." + place)
            found = RENAMED.get((old, name), name)
            if hasattr(module, found):
                return getattr(module, found)
        raise AttributeError("pkg.%s has no %s" % (old, name))


for _name in MOVED:
    sys.modules["pkg." + _name] = Door("pkg." + _name, __doc__)
