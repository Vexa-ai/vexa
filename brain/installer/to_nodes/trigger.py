"""What sets an Automation off: something happens, or it is time. A list: any of these."""
from installer import Refused
from installer.read.values import Call
from installer.to_nodes.setting import refuse_own_value

HAPPENS = {"create_on": "create", "change_on": "change", "fact_on": "fact", "end_on": "end"}
CLOCK = ("every", "daily")


def trigger(said, language, at):
    ones = [one_trigger(one, language, at) for one in (said if isinstance(said, list) else [said])]
    return ones[0] if len(ones) == 1 else ones


def one_trigger(said, language, at):
    if isinstance(said, Call) and said.word in HAPPENS and len(said.given) <= 1:
        kind = {"kind": language.value(said.given[0], said.where)} if said.given else {}
        return {"on": HAPPENS[said.word], **kind, **named(said, language)}
    if isinstance(said, Call) and said.word in CLOCK and len(said.given) == 1:
        each = said.named.get("for_each")
        refuse_own_value([said.given[0], each.get("when") if isinstance(each, dict) else None], language.names, said.where)
        return {said.word: language.value(said.given[0], said.where), **named(said, language)}
    raise Refused("miswritten", 'trigger is %s, every(<seconds, or a Setting>) or daily("HH:MM", zone=..), or a list of them' % ", ".join("%s(..)" % one for one in HAPPENS), at)


def named(said, language): return {name: language.value(one, said.where) for name, one in said.named.items()}


def triggers_of(body): return body["trigger"] if isinstance(body["trigger"], list) else [body["trigger"]]
