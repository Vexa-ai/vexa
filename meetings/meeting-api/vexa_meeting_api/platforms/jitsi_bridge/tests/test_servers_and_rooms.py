"""The declared servers, and how a room is found."""
from __future__ import annotations

import json

import pytest

from vexa_meeting_api.platforms.jitsi_bridge.rooms import InMemoryExpectedRooms, RedisExpectedRooms, room_of_link, sent_room
from vexa_meeting_api.platforms.jitsi_bridge.servers import DeclaredServers, read_servers, servers_from_env
from vexa_meeting_api.platforms.jitsi_bridge.tests.bridge_stand_in import SECRET, server


def test_with_no_setting_nobody_is_let_in():
    assert servers_from_env({}).proven("office", SECRET) is None


def test_a_server_is_known_by_its_secret_and_found_by_its_owner():
    servers = DeclaredServers(read_servers(json.dumps([server()])))
    assert servers.proven("office", SECRET).owner_id == 7
    assert servers.proven("office", None) is None
    assert servers.of_owner(7, "meet.example.org").server_id == "office"
    assert servers.of_owner(8, "meet.example.org") is None
    assert servers.of_owner(7, "meet.example.com") is None
    assert server()["secret_sha256"] not in repr(servers.of_owner(7, "meet.example.org"))


@pytest.mark.parametrize("raw", [
    "{", "{}", "[1]", *(json.dumps([server(**wrong)]) for wrong in (
        {"id": "Office"}, {"owner_id": "7"}, {"owner_id": True}, {"host": "https://meet.example.org"},
        {"secret_sha256": SECRET}, {"starts_by_itself": "yes"}, {"secret": SECRET})),
    json.dumps([server(), server()]), json.dumps([server(), server(id="second")])])
def test_an_entry_that_cannot_be_read_is_refused_without_repeating_it(raw):
    with pytest.raises(ValueError) as wrong:
        read_servers(raw)
    assert SECRET not in str(wrong.value)


@pytest.mark.parametrize("url, found", [
    ("https://Meet.Example.org/Weekly%20Call?jwt=x#config", ("meet.example.org", "weekly%20call")),
    ("https://meet.example.org/tenant/weekly", None), ("https://meet.example.org/", None),
    ("http://meet.example.org/weekly", None), (None, None), ("https://[", None)])
def test_the_room_of_a_link(url, found):
    assert room_of_link(url) == found


@pytest.mark.parametrize("path", ["board", "Board", "K%C3%B6ln%20B%C3%BCro", "K\u00f6ln B\u00fcro", "a!b(c)'d*", "50%25", "%ff"])
def test_a_link_and_the_name_the_server_sends_meet(path):
    _, node = room_of_link(f"https://meet.example.org/{path}")
    assert sent_room(node) == node == node.lower()


@pytest.mark.parametrize("node", ["%62oard", "Board", "k\u00f6ln", "k%C3%B6ln", "a%2fb", "", "x" * 600])
def test_a_name_that_jitsis_page_cannot_make_is_no_room(node):
    assert sent_room(node) is None


class OneRedis:
    """The four commands the adapter uses."""

    def __init__(self):
        self.keys = {}

    async def set(self, key, value, nx=False, ex=None):
        assert ex
        if nx and key in self.keys:
            return None
        self.keys[key] = value
        return True

    async def get(self, key):
        return self.keys.get(key)

    async def eval(self, _script, _count, key, value):
        return self.keys.pop(key, None) if self.keys.get(key) == value else 0

    async def delete(self, key):
        return 1 if self.keys.pop(key, None) is not None else 0


@pytest.mark.parametrize("make", [InMemoryExpectedRooms, lambda: RedisExpectedRooms(OneRedis())])
async def test_a_room_belongs_to_its_newest_run(make):
    rooms = make()
    await rooms.expect("office", "weekly", "1:a")
    await rooms.expect("office", "weekly", "2:b")
    await rooms.forget("office", "weekly", "1:a")
    assert await rooms.run_for("office", "weekly") == "2:b"
    assert await rooms.run_for("other", "weekly") is None
    await rooms.forget("office", "weekly", "2:b")
    assert await rooms.run_for("office", "weekly") is None
    assert [await rooms.first_start("office", "c1"), await rooms.first_start("office", "c1")] == [True, False]
    await rooms.start_again("office", "c1")
    assert [await rooms.first_start("office", "c1"), await rooms.first_start("office", "c2")] == [True, True]
