"""A create writes every field its Type requires: no Field has a default, so a record made without one lands with the core's
shape.warn {what: [required:<field>]}, and one made without its Flow's stage sits in no stage tab (row 16 of the generic
audit: Email's AddInbound filed every Inbound without its stage). The compiler refuses such a tool or automation.

    python3 installer/pkg/tests/create_required_test.py
"""
import os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
from where import PACKAGES                                   # noqa: E402
from pkg.compiler import compile_package                     # noqa: E402
from pkg.disk import from_disk                               # noqa: E402
from pkg.load import Refused                                 # noqa: E402

failed = 0
def check(name, ok, *why):
    global failed; failed += not ok; print(("ok  " if ok else "FAIL") + " " + name + ("" if ok else "  " + repr(why)[:300]))

real = from_disk(PACKAGES)


def email_with(old, new):
    """the brain's own packages, Email's package.py with the first place of one text replaced"""
    def files_of(name):
        files = real(name)
        if name == "email" and files is not None:
            text = files["package.py"].decode()
            assert old in text, old
            files = dict(files, **{"package.py": text.replace(old, new, 1).encode()})
        return files
    return files_of


def refusal(files_of):
    try:
        compile_package(files_of, "email")
        return None
    except Refused as e:
        return str(e)


check("1 Email as it is compiles: every create it declares writes its Type's required fields", refusal(real) is None, refusal(real))
why = refusal(email_with('"kind_of": arg.kind_of, "stage": "new"}', '"kind_of": arg.kind_of}'))
check("2 a tool's create without its Flow's stage is refused, naming the tool, the Type and the field",
      why is not None and "AddInbound" in why and "Inbound" in why and "stage" in why, why)
why = refusal(email_with('"kind_of": arg.kind_of, "stage": "new"}', '"stage": "new"}'))
check("3 any required field, not only the stage: a create without kind_of and the rest is refused too",
      why is not None and "AddInbound" in why and "kind_of" in why, why)
why = refusal(email_with('key={"copy": "record.run_key"},\n                       body={"kind": "AgentJob", "title": "Triage my inbox", "role": "any", "stage": "waiting",',
                         'key={"copy": "record.run_key"},\n                       body={"kind": "AgentJob", "title": "Triage my inbox", "role": "any",'))
check("4 an automation's create is checked the same way", why is not None and "AgentJob" in why and "stage" in why, why)
sys.exit(failed > 0)
