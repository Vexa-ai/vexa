"""People's weekly bot counts: the new read beside the old ones, and what a row sets, against fixtures of the endpoint's answer
(GET /api/brain/weeks: {users: [{id, bots_this_week, bots_last_week, weeks?}], after?}), with and without weeks."""
import json, os, sys
BRAIN = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path[:0] = [os.path.join(BRAIN, "installer"), os.path.join(BRAIN, "core", "api")]
from pkg.corepath import packages_root  # noqa: E402
import automations as core
from pkg import disk
from pkg.compiler import compile_package

parts = compile_package(disk.from_disk(packages_root()), "people")
body = lambda path: json.loads(parts[path])
failed = 0


def check(what, ok):
    global failed
    failed += not ok
    print("ok  " if ok else "FAIL", what)


rows = core.apply_mapping(body("mappings/weeks-of-accounts.json"), {"users": [{"id": "7", "bots_this_week": 0, "bots_last_week": 4}]}, 250)[1]
check("a row keeps a real 0", rows == [("7", {"this_week": 0, "last_week": 4}, [])])
check("an answer with no rows writes nothing", core.apply_mapping(body("mappings/weeks-of-accounts.json"), {"users": []}, 250)[1] == [])
sets = body("automations/account-weeks-read.json")
holds = lambda fields: core.holds(sets["when"], {"fact": {"kind": "mapped", "fields": fields}, "record": {}})
check("both numbers set the record, 0 too", holds({"this_week": 0, "last_week": 0}))
check("a row without them sets nothing", not holds({}) and not holds({"this_week": 1}))
check("it listens to its own rows, never the account rows", sets["trigger"]["kind"] == "AccountWeeks")
conn = body("connections/vexa-accounts.json")
call = conn["calls"]["weeks.list"]
check("the weeks call: GET /api/brain/weeks, after and limit, nothing sent", call["method"] == "GET" and call["path"] == "/api/brain/weeks"
      and call["args"] == ["after", "limit"] and call["money"] is False)
check("the broker keeps weeks too, so a weeks list the endpoint adds needs no new Connection", "users.weeks" in call["keep"])
m = body("mappings/weeks-of-accounts.json")
check("more than 250 rows: the read follows after", m["next"]["token"] == "after" and m["next"]["arg"] == "after" and m["next"]["limit"] >= 2)
with_weeks = {"users": [{"id": 7, "bots_this_week": 3, "bots_last_week": 0, "weeks": [0] * 11 + [3]}], "after": "7"}
without = {"users": [{"id": 8, "bots_this_week": 0, "bots_last_week": 0}]}
cur, rows, over = core.apply_mapping(m, with_weeks, 250)
check("a row with weeks: this and last week are read, and the next page's token is followed", rows[0][:2] == ("7", {"this_week": 3, "last_week": 0})
      and core.next_token(m, with_weeks) == "7" and core.more_of(m, with_weeks)[0] is True and core.more_of(m, without)[0] is False)
check("a quiet account (0 and 0, no weeks) is read as 0 and 0", core.apply_mapping(m, without, 250)[1] == [("8", {"this_week": 0, "last_week": 0}, [])])
check("the core's mapping can't copy a list (convert keeps one value), so weeks is not mapped yet: a core converter first",
      core.convert(None, [1, 2])[0] is False and "weeks" not in m["fields"])
check("VexaAccount takes both numbers", {"bots_this_week", "bots_last_week"} <= set(body("kinds/VexaAccount.json")["fields"]))
bots = conn["calls"]["bots.list"]
check("the bots call rides the same Connection (one service, one Connection): GET /api/brain/bots, after and limit, nothing sent, 10 a minute",
      bots["method"] == "GET" and bots["path"] == "/api/brain/bots" and bots["args"] == ["after", "limit"] and bots["money"] is False
      and bots["cap"] == {"n": 10, "per": "minute"} and conn["calls"]["users.list"]["path"] == "/api/brain/users")
check("it keeps after and exactly the bot row's fields, as the Shell's reader reads them", bots["keep"] == ["after"] + ["bots." + f for f in (
      "bot_id", "account_id", "platform", "requested_at", "joined_at", "ended_at", "duration_seconds", "outcome", "reason", "failure_stage",
      "transcription_enabled", "recording_enabled", "transcript_segments", "first_segment_at", "speakers", "invited", "language_requested",
      "language_detected", "log_ref", "has_saved_logs")])
check("People's one reader of it is read-bots, as People's identity (the service pin's run_as); no other names bots.list",
      [p for p in parts if p.split("/")[0] in ("mappings", "automations") and not p.endswith(".seed.json") and b"bots.list" in parts[p]] == ["automations/read-bots.json"])
sys.exit(failed > 0)
