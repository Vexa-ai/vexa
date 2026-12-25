from pkg import Collection, Declaration, Group


class PeopleRecords(Collection): pass    # the Person and Company records filed in once by their owner


class DomainWriters(Group):
    key = "people:domains-group"
    name = "Company domains"
    text = "The People automations' identity, and nobody else. Its key space holds company_domain:<domain> and domain:<domain>, one record each."
    members = ["@automation"]


class NewPeople(Declaration):
    """each person's own People collection: what People's tools make is filed here, seen by their own account group alone"""
    key = "account.new:people"
    value = {"body": {"kind": "Collection", "name": "People", "shape": "Collection/1"}, "rights": []}
