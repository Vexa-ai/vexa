"""A Type's Meta answer (words/answer.py): the words for a record that a person answers with one press, compiled as the core's page reads
them. The page says only that such a record cannot be answered when a word is off, so each is refused here by name.

    python3 installer/pkg/tests/answer_words_test.py
"""
import json
import os
import re
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))
from pkg.read import Refused, from_disk                    # noqa: E402
from pkg.release import compile_package                    # noqa: E402
from pkg.words import answer as words                      # noqa: E402

SAMPLE = '''"""Sample: a request that a person answers."""
from pkg import Field, Node, Package
from base import PartOf, With


class Request(Node):
    """A question to one person."""
    name = Field(max=80)
    text = Field(max=4000)
    status = Field(max=20, values=["open", "answered"])
    ask = Field(max=20, values=["decision", "design"])
    approves = Field(max=200)
    waits = Field(max=40)

    class Meta:
        title = ["name"]
        answer = ANSWER


package = Package("Sample", "1.0.0", uses={"Base": "^1.0"})
'''
WHOLE = {"open": "open", "to": "answered", "choices_by": "ask", "choices": {"decision": ["Yes", "No"], "design": ["Approve"]},
         "approves": "approves", "approves_for": ["design"], "hash_field": "text", "unblocks": "waits", "unblocks_link": "With"}
disk = from_disk(os.path.join(HERE, "small"))


def compiled(answer):
    def files_of(name):
        return {"package.py": SAMPLE.replace("ANSWER", repr(answer)).encode()} if name == "sample" else disk(name)
    files_of.names = lambda: [*disk.names(), "sample"]
    return json.loads(compile_package(files_of, "sample")["types/Request.json"])["answer"]


def but(**other):
    return {word: value for word, value in {**WHOLE, **other}.items() if value is not None}


class AnswerWords(unittest.TestCase):
    def test_the_words_come_out_as_the_page_reads_them(self):
        self.assertEqual(compiled(WHOLE), {**WHOLE, "unblocks_link": 134})
        short = {word: WHOLE[word] for word in ("open", "to", "choices_by", "choices")}
        self.assertEqual(compiled(short), short)

    def test_a_button_is_what_the_page_takes_for_one(self):
        with open(os.path.join(HERE, "..", "..", "..", "core", "api", "signin", "confirm.py"), encoding="utf-8") as f:
            page = re.search(r'^CHOICE = re\.compile\(r"(.*)\\Z"\)$', f.read(), re.M).group(1)
        self.assertEqual(words.CHOICE.pattern, page)

    def test_a_word_that_is_off_is_refused_by_name(self):
        for answer, what in ((None, "holds"), (but(choices=None), "holds"), (but(more=1), "holds"), (but(choices_by="nope"), "choices_by names 'nope'"),
                             (but(approves="nope"), "approves names 'nope'"), (but(unblocks="nope"), "unblocks names 'nope'"),
                             (but(open="waiting"), "status cannot be 'waiting'"), (but(to="open"), "the same"), (but(to=""), "status cannot be ''"),
                             (but(choices={}), "choices is"), (but(choices={"decision": []}), "choices is"), (but(choices={"decision": ["Yes!"]}), "choices is"),
                             (but(choices={"decision": ["Yes", "yes"]}), "choices is"), (but(choices={"other": ["Yes"]}, approves_for=None), "ask cannot be 'other'"),
                             (but(approves_for=["other"]), "approves_for"), (but(approves=None, hash_field=None), "approves_for"),
                             (but(approves=None, approves_for=None), "hash_field"), (but(unblocks=None), "unblocks_link"),
                             (but(unblocks_link=134), "unblocks_link"), (but(unblocks_link="Request"), "no LinkKind"), (but(unblocks_link="PartOf"), "no LinkKind")):
            with self.subTest(answer=answer), self.assertRaisesRegex(Refused, what):
                compiled(answer)


if __name__ == "__main__":
    unittest.main()
