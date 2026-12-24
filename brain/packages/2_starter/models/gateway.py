"""The connection to a meetings API, opened with the person's own key."""
from pkg import Field, Node


class KeyConnection(Node):
    """One outside service a person connects with their own key. The record holds no key: the person types it on the brain's own
    connect page, and the credential broker keeps it. The broker reads exactly these fields and refuses any other."""
    service = Field(max=40, required=True)
    host = Field(max=253, required=True, note="the API's host name, nothing else")
    why = Field(max=160, required=True)
    key_hint = Field(max=240, required=True)
    key_in = Field(max=64, required=True, note="the header the key goes in")
    headers = Field(shape={})
    calls = Field(shape={}, required=True, note="what may be read")
    check = Field(shape={}, required=True, note="the read a new key is tried with")

    class Meta:
        strict = True
