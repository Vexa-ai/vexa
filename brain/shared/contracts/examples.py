"""The examples of a contract, and the ways to run them. Each side runs them on its own code, and so does the double that stands in for it.

    examples.run("jobs", "core/api/tools", take)     the side that answers, and whoever reads a form
    examples.ask("broker", "core/api/connections", do)    the side that asks: is it this question, and does it get on with this answer
    examples.wrote("fact", "core/sql/create", …)     the side that writes and is asked nothing: is all it really wrote of the form?
    examples.answer("jobs", asks)                    what the contract answers; a double says nothing else

An answer is the one that stands in the example, field for field: one too many is as wrong as one too few. "?" stands there for any value.
A question the contract does not have stops the test: who needs it writes an example first, and so the other side learns of it."""
import functools
import json
import pathlib
import re
from typing import Any, Callable, Iterator, NamedTuple

HERE = pathlib.Path(__file__).parent
ANY = "?"


class Example(NamedTuple):
    name: str                                              # the file, and the number in it when it holds several
    title: str
    form: str                                              # "<file>#/$defs/<form>"
    taken: bool
    value: Any
    why: str                                               # what is wrong with a refused one

    @property
    def asked(self) -> bool: return isinstance(self.value, dict) and set(self.value) == {"asks", "answers"}


class NotInContract(BaseException):
    """Not an Exception: code that catches whatever goes wrong must not hide that the contract does not know this."""


# ---- running them

def run(contract: str, side: str, take: Callable[[Any], Any], *forms: str) -> int:
    """* `take` is the side's own code: given the value of a form it says True when it takes it; given what is asked it gives the answer. With names of
    forms only theirs are run: another test, of this side or the other, runs the rest. Gives how many were tried; raises with all that came out otherwise."""
    wrong, tried = [], 0
    for example in of(contract, *forms):
        tried += 1
        if example.asked and not example.taken:                    # nobody can ask it, so no side answers it: its form is what refuses it
            wrong += _asked_all_the_same(contract, example)
            continue
        got = take(example.value["asks"] if example.asked else example.value)
        if example.asked: wrong += ["%s: %s" % (_name(example), w) for w in _otherwise(contract, example.value, got)]
        elif bool(got) != example.taken: wrong.append("%s: %s" % (_name(example), "refused, and should be taken" if example.taken else "taken, and should be refused: " + example.why))
    return _tell(contract, side, wrong, tried)


def ask(contract: str, side: str, do: Callable[[Any, Callable[[Any], Any]], Any], *forms: str) -> int:
    """* `do(asks, send)` lets the side's own code ask for what `asks` says. `send` stands where the other side would: it is given what was really asked,
    looks whether that is the question of the contract, and gives the contract's answer. The code must take it without a fault."""
    wrong, tried = [], 0
    for example in of(contract, *forms):
        if not example.asked: continue
        tried += 1
        if not example.taken:
            wrong += _asked_all_the_same(contract, example)
            continue
        sent = []
        def send(question, example=example, sent=sent):
            sent.append(question)
            return json.loads(json.dumps(example.value["answers"]))
        try: do(example.value["asks"], send)
        except Exception as e: wrong.append("%s: its answer was not taken: %r" % (_name(example), e))
        if not sent: wrong.append("%s: nothing was asked" % _name(example))
        wrong += ["%s: asked %s, not %s" % (_name(example), _short(q), _short(example.value["asks"])) for q in sent if not same(example.value["asks"], q)]
    return _tell(contract, side, wrong, tried)


def wrote(contract: str, side: str, form: str, values: list) -> int:
    """* All that the side's own code really wrote: each is of this form. For a side that nobody asks, so that no example can be put to it."""
    return _tell(contract, side, ["%s: %s" % (_short(value), wrong) for value in values if (wrong := fits(contract, form, value))], len(values))


def answer(contract: str, asks: Any, *forms: str) -> Any:
    """* The contract's answer to this question, for a double to give."""
    for example in of(contract, *forms):
        if example.asked and example.taken and same(example.value["asks"], asks): return json.loads(json.dumps(example.value["answers"]))
    raise NotInContract("the contract %s has no example of %s" % (contract, _short(asks)))


# ---- reading them

def of(contract: str, *forms: str) -> Iterator[Example]:
    """* The examples of a contract; with names of forms, only theirs. Always file by file by name, and in a file as they stand there: two may ask the
    same and hear another answer, and then a test tells them apart by their order."""
    for path in sorted((HERE / contract / "golden").rglob("*.json")):
        read = json.loads(path.read_text(encoding="utf-8"))
        for number, one in enumerate(read if isinstance(read, list) else [read], 1):
            file = path.relative_to(HERE / contract / "golden").as_posix()
            name = "%s:%d" % (file, number) if isinstance(read, list) else file
            example = Example(name, one["title"], one["schema"], one["verdict"] == "accept", one["value"], one.get("why", ""))
            if not forms or example.form.rsplit("/", 1)[-1] in forms: yield example


def same(said: Any, got: Any) -> bool:
    """* Is this what the contract says? No field more and none less; "?" is anything."""
    if said == ANY: return True
    if isinstance(said, dict): return isinstance(got, dict) and set(said) == set(got) and all(same(v, got[k]) for k, v in said.items())
    if isinstance(said, list): return isinstance(got, list) and len(said) == len(got) and all(map(same, said, got))
    return type(said) is type(got) and said == got


# ---- the forms

def fits(contract: str, form: str, value: Any, any_fits: bool = False) -> str | None:
    """* What keeps this value from being of the form, in words; None when it is. `any_fits`: "?" stands for a value."""
    wrong = next(iter(_judge(contract, form, any_fits).iter_errors(value)), None)
    return wrong and "%s: %s" % ("/".join(map(str, wrong.absolute_path)) or "the whole", wrong.message[:200])


def address_of(asks: dict) -> dict | None:
    """* The line of api/addresses.json that a question of `api` goes to. A whole word in an address comes before one in {}."""
    path = asks["path"].partition("?")[0]
    fit = [a for a in _addresses() if asks["method"] in a["methods"] and re.fullmatch(re.sub(r"\\\{\w+\\\}", "[^/]+", re.escape(a["path"])), path)]
    return min(fit, key=lambda a: a["path"].count("{"), default=None)


def misfits(contract: str, value: dict, got: Any) -> Iterator[str]:
    """* What is wrong with an answer by its form, beside what the example says: in `api` the form stands with the address, and every no has one form."""
    if contract != "api" or not isinstance(got, dict) or got.get("status") is None: return
    line = address_of(value["asks"])
    form = "api.schema.json#/$defs/refusal" if got["status"] >= 400 else (line or {}).get("gives")
    wrong = form and fits(contract, form, got["body"], any_fits=True)
    if wrong: yield "its body is not of the form %s: %s" % (form, wrong)
    if got["status"] < 400 and line and "takes" in line:
        wrong = fits(contract, line["takes"], value["asks"].get("body"))
        if wrong: yield "it was asked in another form than %s, and answered yes: %s" % (line["takes"], wrong)


@functools.cache
def _addresses() -> list: return json.loads((HERE / "api/addresses.json").read_text(encoding="utf-8"))["addresses"]


@functools.cache
def _forms() -> Any:
    """every form of every contract by its `$id`, so that one may lean on another"""
    from referencing import Registry, Resource                # only who compares with a form needs these
    from referencing.jsonschema import DRAFT202012
    read = [Resource.from_contents(json.loads(path.read_text(encoding="utf-8")), default_specification=DRAFT202012) for path in sorted(HERE.glob("*/*.schema.json"))]
    return Registry().with_resources((one.id(), one) for one in read)


@functools.cache
def _judge(contract: str, form: str, any_fits: bool) -> Any:
    from jsonschema import Draft202012Validator, validators
    file, _, place = form.partition("#")
    schema = json.loads((HERE / contract / file).resolve().read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    judge = Draft202012Validator
    if any_fits:                                              # a "?" is of whatever form is asked there
        def but_for_any(rule): return lambda judge, said, value, form: None if value == ANY else rule(judge, said, value, form)
        judge = validators.extend(judge, {word: but_for_any(rule) for word, rule in judge.VALIDATORS.items()})
    return judge({"$ref": schema["$id"] + "#" + place}, registry=_forms())


# ---- telling

def _otherwise(contract, value, got):
    if not same(value["answers"], got): yield "answers %s, not %s" % (_short(got), _short(value["answers"]))
    yield from misfits(contract, value, got)


def _name(example): return "%s (%s)" % (example.title, example.name)


def _short(value): return json.dumps(value, default=str, ensure_ascii=False)[:300]


def _asked_all_the_same(contract, example):
    if not fits(contract, example.form, example.value, any_fits=True): yield "%s: its form takes it, and should refuse it: %s" % (_name(example), example.why)


def _tell(contract, side, wrong, tried):
    if not tried: wrong.append("no example was found, so nothing was proved")
    if wrong: raise AssertionError("%s does not keep the contract %s:\n  %s" % (side, contract, "\n  ".join(wrong)))
    return tried
