"""What the brain keeps of a release: whole, or the files that differ from one that is whole; and it reads back as it was."""
import hashlib
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")))
from pkg.install import in_force                                            # noqa: E402
from pkg.read import Refused                                            # noqa: E402

FILES = {"package.py": "v1", "ui/large.js": "x" * 5000, "ui/small.css": "a{}"}


class Brain:
    """Reads the records it is given, ended or not"""
    def __init__(self, **bodies):
        self.bodies = {"release:Notes@" + version.replace("_", "."): body for version, body in bodies.items()}

    def read(self, key, ended=False, here=False):
        return self.bodies.get(key)


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


def release(version, files, **more):
    return {"kind": "PackageRelease", "package": "Notes", "version": version, "digest": "d" + version, "files": files, **more}


def recorded(brain, version, files, before):
    record = {"key": "release:Notes@" + version, "body": release(version, files)}
    return in_force.only_what_differs(brain, record, before and {"release": "Notes@" + before})["body"]


class Differs(unittest.TestCase):
    def test_the_first_release_is_whole(self):
        self.assertEqual(recorded(Brain(), "1.0.0", FILES, None)["files"], FILES)

    def test_the_next_one_holds_what_differs_and_reads_back_whole(self):
        brain, files = Brain(**{"1_0_0": release("1.0.0", FILES)}), dict(FILES, **{"ui/small.css": "b{}"})
        body = recorded(brain, "1.0.1", files, "1.0.0")
        self.assertEqual(body["files"], {"package.py": "v1", "ui/small.css": "b{}"})
        self.assertEqual((body["base"], body["same"]), ("release:Notes@1.0.0", {"ui/large.js": sha(FILES["ui/large.js"])}))
        brain.bodies["release:Notes@1.0.1"] = body
        self.assertEqual(in_force.files_of(brain, "Notes@1.0.1", "d1.0.1"), {path: text.encode() for path, text in files.items()})

    def test_never_a_chain(self):
        brain = Brain(**{"1_0_0": release("1.0.0", FILES)})
        brain.bodies["release:Notes@1.0.1"] = recorded(brain, "1.0.1", dict(FILES, **{"ui/small.css": "b{}"}), "1.0.0")
        self.assertEqual(recorded(brain, "1.0.2", dict(FILES, **{"ui/small.css": "c{}"}), "1.0.1")["base"], "release:Notes@1.0.0")

    def test_when_more_than_half_differs_it_is_whole(self):
        body = recorded(Brain(**{"1_0_0": release("1.0.0", FILES)}), "1.0.1", dict(FILES, **{"ui/large.js": "y" * 5000}), "1.0.0")
        self.assertNotIn("base", body)

    def test_a_release_kept_against_something_else_is_refused(self):
        good = release("1.0.1", {"package.py": "v2"}, base="release:Notes@1.0.0", same={"ui/small.css": sha("a{}")})
        whole = release("1.0.0", FILES)
        for name, base, body in (("another text", dict(whole, files=dict(FILES, **{"ui/small.css": "z{}"})), good),
                                 ("a base that is not whole", dict(whole, base="release:Notes@0.9.0"), good),
                                 ("another package's", dict(whole, package="Tasks"), good),
                                 ("no base there", None, good),
                                 ("a file kept twice", whole, dict(good, files=dict(good["files"], **{"ui/small.css": "a{}"})))):
            with self.subTest(name), self.assertRaises(Refused):
                in_force.files_of(Brain(**{"1_0_0": base, "1_0_1": body}), "Notes@1.0.1", "d1.0.1")

    def test_a_release_that_is_not_the_one_in_force_is_refused(self):
        with self.assertRaises(Refused):
            in_force.files_of(Brain(**{"1_0_0": release("1.0.0", FILES)}), "Notes@1.0.0", "another digest")


class Types(unittest.TestCase):
    def asked(self, old, new):
        class Held(Brain):
            def ahead(self, keys):
                self.asked_ahead = keys

            def read(self, key, ended=False, here=False):
                return old if key == "type:Note" else None
        parts = {"release.json": json.dumps({"digest": "d"}), "types/note.json": json.dumps({"name": "Note", **new})}
        return in_force.check_types(Held(), parts, "notes")

    def test_a_field_that_goes_is_said_one_inside_a_shape_too(self):
        old = {"fields": {"text": {}, "owner": {}, "words": {"shape": [{"where": {}, "text": {}}]}}}
        new = {"fields": {"text": {}, "words": {"shape": [{"text": {}}]}}}
        self.assertEqual(self.asked(old, new), ["notes takes away owner, words.where of Note"])
        self.assertEqual(self.asked(old, old), [])

    def test_a_change_of_who_sees_and_changes_the_records_is_said(self):
        old = {"fields": {}, "access": {"see": "the person", "change": "the person"}}
        self.assertEqual(self.asked(old, {"fields": {}, "access": {"see": "everyone", "change": "the person"}, "written_by": ["add_note"]}),
                         ["notes moves who sees and changes each Note: access, written_by"])
        self.assertEqual(self.asked(old, old), [])


if __name__ == "__main__":
    unittest.main()
