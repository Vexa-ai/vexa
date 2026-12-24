"""Declared graph members lower to existing steps and are never body fields."""
import unittest
from where import FULL as PACKAGES
from pkg.compiler import Packages, type_body
from pkg.disk import from_disk
from pkg.load import Refused

FILES = {
    "package.py": b"""from pkg import Package
from . import parents, children
package = Package("Sample", "1.0.0", uses={"Base":"^1.0"})
""",
    "parents.py": b"""from pkg import Node, Field, Reverse
from .children import Child
class Parent(Node):
    name = Field(max=30)
    children = Reverse(Child.parent)
""",
    "children.py": b"""from pkg import Node, Field, Relation, Tool, Ref, do, arg
from base import Within
class Child(Node):
    name = Field(max=30)
    parent = Relation("Parent", via=Within)
class Connect(Tool):
    "Connect child to parent."
    child = Ref(Child, required=True)
    parent = Ref(Parent, required=True)
    steps = [do.link(Child.parent, frm=arg.child, to=arg.parent)]
"""}


def schema(old=b"", new=b""):
    source = {path: data.replace(old, new) for path, data in FILES.items()}
    packages = Packages(lambda name: source if name == "sample" else from_disk(PACKAGES)(name))
    pkg = packages.get("sample")
    return pkg, {n: type_body(packages, cls, pkg) for n, cls in pkg.classes.items()}


class Relations(unittest.TestCase):
    def test_retired_fields(self):
        source = b"class Child(Node):"
        def declaration(fields):
            return schema(source, source + b"\n    class Meta:\n        retired_fields = " + fields)
        _, types = declaration(b'["old_name"]')
        self.assertEqual(types["Child"]["retired_fields"], ["old_name"])
        for invalid in (b'"old_name"', b'["kind"]', b'["name"]', b'["bad-key"]'):
            with self.subTest(value=invalid), self.assertRaises(Refused):
                declaration(invalid)

    def test_endpoints(self):
        pkg, types = schema()
        a = types["Parent"]["relations"]["children"]
        b = types["Child"]["relations"]["parent"]
        self.assertEqual((a["dir"], b["dir"]), ("in", "out"))
        self.assertEqual(a["code"], b["code"])
        self.assertEqual(pkg.tools["Connect"].steps[0].link_kind, "Within")
        self.assertNotIn("children", types["Parent"]["fields"])
        self.assertNotIn("parent", types["Child"]["fields"])

    def test_invalid_bindings_and_endpoints(self):
        for old, new in [
            (b"from pkg import Package", b"from pkg import Package\nfrom base import Filed as Within"),
            (b"from pkg import Package", b"from pkg import Package\nfrom base import Named as Child"),
            (b"frm=arg.child", b'frm="missing"'),
            (b"frm=arg.child", b"frm=it"),
            (b"do.link(Child.parent, frm=arg.child", b'do.create(as_="p", body={"kind":"Parent"}), do.link(Child.parent, frm="p"'),
            (b"class Parent(Node):", b"from pkg import View, it, links, each\nclass Wrong(View):\n    on = Parent\n    rows = each(links(it, Child.parent))\nclass Parent(Node):")
        ]:
            with self.subTest(new=new), self.assertRaises(Refused):
                schema(old, new)

    def test_invalid_declarations(self):
        for old, new in [(b"Reverse(Child.parent)", b"Reverse(Child.missing)"),
                         (b"Ref(Child,", b"Ref(Parent,"), (b"via=Within", b"via=Parent"),
                         (b"import parents, children", b"import parents, missing"),
                         (b"via=Within", b"via=Within()"), (b"from base import Within", b"print(0)")]:
            with self.subTest(old=old), self.assertRaises(Refused):
                schema(old, new)


class Structure(unittest.TestCase):
    def test_installed_module_wins_over_local_edits(self):
        from unittest.mock import patch, Mock
        from pkg import install
        installed = {"package.py": b"installed", "src/tools/links.py": b"old"}
        local = {"package.py": b"local", "tools/links.py": b"new"}
        brain = Mock()
        brain.read.return_value = {"body": '{"version":"1.0.0"}'}
        with patch.object(install, "installed_files", return_value=installed):
            self.assertIs(install.used_package(brain, "sample", lambda _: local,
                {"name":"Child", "uses":{"Sample":"^1.0.0"}}), installed)

    def test_module_is_not_an_asset(self):
        from types import SimpleNamespace
        from pkg.compiler import add_files
        for section in ("connections", "tools", "automations"):
            path = section + "/links.py"
            pkg = SimpleNamespace(dir="sample", modules={path}, files={path:b"x"}, line={"files":[section+"/*"]})
            parts = {}
            add_files(pkg, parts)
            self.assertNotIn(path, parts)

    def test_graph_contract(self):
        from pkg.declarations import check_update
        edge = dict(kind="Parent", code=162, dir="out")
        old = dict(name="Child", fields={}, relations={"parent": edge}, strict=True)
        renamed = dict(old, relations={"guardian": edge}, retired_fields=["parent"])
        check_update(old, renamed)
        from pkg.compiler import kind_of
        self.assertEqual(kind_of(renamed, None, None, False)["base"]["reserved_fields"], ["guardian", "parent"])
        with self.assertRaises(Refused):
            check_update(old, dict(old, relations={"guardian": edge}))
        with self.assertRaises(Refused):
            check_update(renamed, dict(renamed, retired_fields=[]))
        with self.assertRaises(Refused):
            check_update(renamed, dict(renamed, fields={"parent": {}}))
        for invalid in [dict(strict=False), dict(fields={"parent": {}}), dict(relations={}),
                        dict(relations={"parent": dict(edge, dir="in")})]:
            with self.assertRaises(Refused):
                check_update(old, {**old, **invalid})

    def test_nested_modules(self):
        from pkg.load import load
        files = {"package.py": FILES["package.py"].replace(b"from . import parents, children",
                    b"from .models import parents, children\nfrom .tools import links"),
                 "models/parents.py": FILES["parents.py"],
                 "models/children.py": FILES["children.py"].split(b"class Connect")[0],
                 "tools/links.py": b"from pkg import Tool, Ref, do, arg\nfrom ..models.children import Child\n"
                                   b"from ..models.parents import Parent\nclass Connect" + FILES["children.py"].split(b"class Connect")[1]}
        for prefix in ("", "src/"):
            source = {prefix + k if "/" in k else k: v for k,v in files.items()}
            self.assertIn("Connect", load("sample", source).tools)
        with self.assertRaises(Refused):
            load("sample", {**files, "models/children.py": FILES["children.py"]})


if __name__ == "__main__":
    unittest.main()
