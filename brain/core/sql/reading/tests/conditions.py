"""A search and a run judge one condition alike: the examples of shared/contracts/language, worked out by the database. core/api/language runs the same ones."""
import json

from shared.contracts import examples
from shared.stand.database import fresh

KNOWS = set(json.loads((examples.HERE / "language" / "condition.schema.json").read_text(encoding="utf-8"))["$defs"]["of_a_search"]["enum"])
NOW = "2030-01-01T00:00:00Z"
# `v` a value, `r` the record, `n` the time
WORKED_OUT = """SELECT CASE WHEN v IS NULL THEN '{"nothing": true}' ELSE jsonb_build_object('gives', v) END
                  FROM (SELECT core_value(%s::jsonb, %s::jsonb, %s::timestamptz) AS v) x"""
HOLDS = "SELECT core_holds(%s::jsonb, %s::jsonb, %s::timestamptz)"


def operations(said):
    """the names of all of them, those inside others too"""
    if isinstance(said, dict) and said.keys() == {"op", "args"}: yield said["op"]
    for one in said.values() if isinstance(said, dict) else said if isinstance(said, list) else (): yield from operations(one)


def of_a_search(asks):
    """a search knows few operations and reads the record alone; and the database always has a clock and the usual limit of now_plus, so an example without them is not for it"""
    said, so_far = json.dumps(asks.get("value", asks.get("condition"))), asks["so_far"]
    used = set(operations(json.loads(said)))
    return set(so_far) <= {"record", "now"} and used <= KNOWS - {"now_plus"} and ("now" in so_far or not used & {"now", "past", "future"})


def main():
    database, tried, wrong = fresh("conditions", up_to="reading"), 0, []

    def worked_out(sql, said, so_far):
        return database.owner.execute(sql, (json.dumps(said), json.dumps(so_far.get("record", {})), so_far.get("now", NOW))).fetchone()[0]

    for example in examples.of("language", "searched", "asked", "worked_out"):
        asks, form = example.value["asks"], example.form.rsplit("/", 1)[-1]
        if form == "searched":                                   # what a search takes, the database can work out: it raises at a word it does not know
            if example.value["answers"]:
                for one in asks["condition"].get("any", [asks["condition"]]): worked_out(HOLDS, one, {"record": {"a": "x"}})
            continue
        if not of_a_search(asks): continue
        got = worked_out(HOLDS, asks["condition"], asks["so_far"]) if form == "asked" else worked_out(WORKED_OUT, asks["value"], asks["so_far"])
        tried += 1
        if got != example.value["answers"]: wrong.append("%s, %s: %s, not %s" % (example.name, example.title, got, example.value["answers"]))
    print("\n".join(wrong) or "%d examples came out as they are written" % tried)
    return len(wrong)


if __name__ == "__main__":
    raise SystemExit(main())
