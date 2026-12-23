"""Unit tests for ``collector.meeting_link.parse_meeting_url`` — the pasted-link →
``(platform, native_meeting_id)`` oracle (the server twin of the terminal's
``parseMeetingInput``). Route-level coverage rides test_planned_meetings.py /
test_calendar_sync.py; this file pins the per-platform parse table directly,
with jitsi as the newest row. Pure string logic — no app, no DB.
"""
from __future__ import annotations

import pytest

from vexa_meeting_api.bots.spawn.service import construct_meeting_url
from vexa_meeting_api.meeting.record.meeting_link import find_meeting_link, find_meeting_links, parse_meeting_url


class TestParseJitsi:
    def test_canonical_room(self):
        assert parse_meeting_url("https://meet.jit.si/VexaStandup") == ("jitsi", "VexaStandup")

    def test_room_case_preserved(self):
        assert parse_meeting_url("https://meet.jit.si/MyRoom") == ("jitsi", "MyRoom")

    def test_trailing_slash(self):
        assert parse_meeting_url("https://meet.jit.si/MyRoom/") == ("jitsi", "MyRoom")

    def test_url_encoded_room_stays_encoded(self):
        # The native id is embedded back into URL templates / path params, so the
        # percent-encoded form IS the id — decoding would corrupt the round-trip.
        assert parse_meeting_url("https://meet.jit.si/Team%20Sync") == ("jitsi", "Team%20Sync")

    def test_bare_origin_rejected(self):
        assert parse_meeting_url("https://meet.jit.si/") is None

    def test_multi_segment_path_rejected(self):
        assert parse_meeting_url("https://meet.jit.si/a/b") is None

    def test_self_hosted_jitsi_host_inferred(self):
        # A host naming jitsi is a jitsi deployment; the caller keeps the raw URL as
        # meeting_url so the bot joins on that host, not the meet.jit.si template.
        # The native id embeds the host (room@host) — a jitsi room is deployment-scoped,
        # so same-named rooms on different deployments never share an identity key.
        assert parse_meeting_url("https://jitsi.example.org/MyRoom") == ("jitsi", "MyRoom@jitsi.example.org")

    def test_self_hosted_meet_convention_inferred_on_paste(self):
        assert parse_meeting_url("https://meet.example.org/TeamSync") == ("jitsi", "TeamSync@meet.example.org")
        # Regionalized deployments put "meet" mid-hostname.
        assert parse_meeting_url("https://eu.meet.example.org/QualifiedRoomName") == (
            "jitsi",
            "QualifiedRoomName@eu.meet.example.org",
        )
        # "meet" must be a whole label — meetings.example.org is NOT a jitsi convention.
        assert parse_meeting_url("https://meetings.example.org/Room") is None
        # …and NOT in the free-text (ICS) scan, where the meet-label rule is too loose.
        assert parse_meeting_url("https://eu.meet.example.org/TeamSync", generic_hosts=False) is None
        # meet.google.com is claimed by the Meet rule first — never captured by the fallback.
        assert parse_meeting_url("https://meet.google.com/abc-defg-hij") == ("google_meet", "abc-defg-hij")


class TestParseExistingPlatformsUnchanged:
    def test_gmeet(self):
        assert parse_meeting_url("https://meet.google.com/abc-defg-hij") == ("google_meet", "abc-defg-hij")

    def test_zoom(self):
        assert parse_meeting_url("https://us05web.zoom.us/j/84000000051?pwd=x") == ("zoom", "84000000051")

    def test_teams_short(self):
        assert parse_meeting_url("https://teams.live.com/meet/9300000000021?p=abc") == ("teams", "9300000000021")


class TestFindMeetingLinkJitsi:
    def test_found_in_free_text(self):
        got = find_meeting_link("Join us: https://meet.jit.si/VexaStandup today")
        assert got == ("jitsi", "VexaStandup", "https://meet.jit.si/VexaStandup")

    def test_meet_label_host_not_imported_from_free_text(self):
        # The meet-label convention is pasted-link-only — an ICS full of arbitrary
        # links must not guess rooms. Declaring the host (below) is the opt-in.
        assert find_meeting_link("agenda: https://eu.meet.example.org/Weekly") is None


class TestFindMeetingLinks:
    """Every recognizable link in the text, in order, each URL once — the calendar reader picks."""

    def test_all_links_in_text_order(self):
        text = ("Join with Google Meet: https://meet.google.com/abc-defg-hij\n"
                "Телемост: https://telemost.yandex.ru/j/12345678901234567890")
        assert find_meeting_links(text) == [
            ("google_meet", "abc-defg-hij", "https://meet.google.com/abc-defg-hij"),
            ("telemost", "12345678901234567890", "https://telemost.yandex.ru/j/12345678901234567890"),
        ]

    def test_repeated_url_listed_once_and_non_meeting_urls_skipped(self):
        text = ("agenda https://docs.google.com/document/d/abc, room https://meet.jit.si/Standup "
                "(again: https://meet.jit.si/Standup)")
        assert find_meeting_links(text) == [("jitsi", "Standup", "https://meet.jit.si/Standup")]

    def test_empty_text_yields_nothing_and_first_link_matches_the_singular(self):
        assert find_meeting_links("") == []
        text = "a https://meet.google.com/abc-defg-hij then https://telemost.yandex.ru/j/1"
        assert find_meeting_link(text) == find_meeting_links(text)[0]


class TestConfiguredJitsiHosts:
    def test_declared_host_parses_and_imports(self, monkeypatch):
        monkeypatch.setenv("VEXA_JITSI_HOSTS", "eu.meet.example.org, calls.example.io")
        # Pasted link on a declared host — parses in strict mode too. Declared or not, a
        # non-canonical deployment's native id stays deployment-scoped (room@host).
        assert parse_meeting_url("https://eu.meet.example.org/Weekly", generic_hosts=False) == (
            "jitsi",
            "Weekly@eu.meet.example.org",
        )
        # A declared host with NO jitsi/meet naming at all.
        assert parse_meeting_url("https://calls.example.io/Standup", generic_hosts=False) == (
            "jitsi",
            "Standup@calls.example.io",
        )
        # Calendar (ICS) free-text scan now imports it — the point of the setting.
        got = find_meeting_link("agenda: https://eu.meet.example.org/Weekly today")
        assert got == ("jitsi", "Weekly@eu.meet.example.org", "https://eu.meet.example.org/Weekly")

    def test_unset_env_declares_nothing(self, monkeypatch):
        monkeypatch.delenv("VEXA_JITSI_HOSTS", raising=False)
        assert parse_meeting_url("https://calls.example.io/Standup") is None


class TestConstructMeetingUrl:
    def test_telemost_canonical_url(self):
        assert construct_meeting_url("telemost", "1111111111") == (
            "https://telemost.yandex.ru/j/1111111111"
        )

    @pytest.mark.parametrize("bad", ["abc", "123/../x", "", "1" * 33])
    def test_telemost_id_that_is_not_a_number_builds_no_link(self, bad):
        assert construct_meeting_url("telemost", bad) is None

    def test_jitsi_requires_explicit_url(self):
        # A jitsi room name is deployment-scoped — constructing a URL from the bare id
        # would join the PUBLIC meet.jit.si room of that name (the wrong meeting), so
        # jitsi has no template: callers pass meeting_url, like zoom.
        assert construct_meeting_url("jitsi", "VexaStandup") is None

    def test_zoom_still_requires_explicit_url(self):
        assert construct_meeting_url("zoom", "84000000051") is None


class TestParseZoomHostedDomain:
    """Zoom served under somebody else's hostname — the twin of the MCP link parser's
    hosted-domain branch (fr_042129f5d53aa543), kept in step with it deliberately: the two
    parsers answer the same question on two doors, and a link that parses on one and 422s on the
    other is the worst of both.

    Matched on the PATH SHAPE plus a passcode parameter, never on the hostname — the hostname is
    the part a hosted front door replaces.
    """

    LFX = ("https://zoom-lfx.platform.linuxfoundation.org/meeting/96000000084"
           "?password=placeholder-passcode-not-a-secret")

    def test_the_linux_foundation_link(self):
        assert parse_meeting_url(self.LFX) == ("zoom", "96000000084")

    def test_a_host_that_does_not_say_zoom_at_all(self):
        assert parse_meeting_url("https://meetings.example.org/j/98765432101?pwd=placeholder-pwd") == (
            "zoom", "98765432101",
        )

    def test_without_a_passcode_it_is_not_claimed(self):
        """The negative case: a bare numeric path on an unknown host is not a meeting."""
        assert parse_meeting_url("https://meetings.example.org/meeting/98765432101") is None

    def test_an_ordinary_page_with_a_number_in_it_is_not_claimed(self):
        assert parse_meeting_url("https://news.example.org/article/96000000084?password=x") is None

    def test_the_ics_free_text_scan_does_not_infer_it(self):
        """``generic_hosts=False`` exists so a calendar description full of arbitrary links does
        not import one as a meeting; a hostname-free inference is exactly what it excludes."""
        hostname_free = "https://meetings.example.org/j/98765432101?pwd=placeholder-pwd"
        assert parse_meeting_url(hostname_free, generic_hosts=False) is None
        assert find_meeting_link(f"join here {hostname_free} thanks") is None
        # The LFX host is a different case and is unaffected: it literally contains "zoom", so the
        # long-standing hostname branch claims it in every mode, free-text scan included.
        assert find_meeting_link(f"join here {self.LFX} thanks") == (
            "zoom", "96000000084", self.LFX,
        )

    def test_a_declared_jitsi_host_is_not_overruled(self, monkeypatch):
        monkeypatch.setenv("VEXA_JITSI_HOSTS", "video.corp.example")
        assert parse_meeting_url("https://video.corp.example/j/12345678901?pwd=x") is None


class TestHostnameSpoofing:
    """A hostname matched by SUBSTRING can be spoofed from both ends, and both ends are cheap:
    the attacker owns the registrable domain in ``teams.live.com.evil.example`` and owns the
    label in ``evilteams.live.com``. Either one used to satisfy ``"teams.live.com" in host``.
    The parser now compares the parsed ``hostname`` exactly, or as a dot-separated subdomain of
    a listed host (CodeQL py/incomplete-url-substring-sanitization).

    The assertion that matters is that the spoof is not answered with the REAL platform — a
    caller acting on ``("teams", <id>)`` sends a bot to Microsoft on an attacker's say-so.
    """

    def test_google_meet_suffix_spoof_is_not_google_meet(self):
        # Falls through to the pasted-link jitsi naming heuristic (the host does carry a "meet"
        # label), which is honest about what it is — what it must never do is claim google_meet.
        got = parse_meeting_url("https://meet.google.com.evil.example/abc-defg-hij")
        assert got != ("google_meet", "abc-defg-hij")
        assert got is None or got[0] == "jitsi"

    def test_google_meet_in_the_path_is_not_google_meet(self):
        assert parse_meeting_url("https://evil.example/meet.google.com/abc-defg-hij") is None

    def test_teams_suffix_spoof_is_not_claimed(self):
        assert parse_meeting_url(
            "https://teams.live.com.evil.example/l/meetup-join/19:meeting_AbCd@thread.v2"
        ) is None
        assert parse_meeting_url(
            "https://teams.microsoft.com.evil.example/meet/9300000000021?p=x"
        ) is None

    def test_teams_prefix_spoof_is_not_claimed(self):
        assert parse_meeting_url("https://eviltteams.live.com/meet/9300000000021?p=x") is None
        assert parse_meeting_url("https://notteams.microsoft.com/meet/9300000000021?p=x") is None

    def test_real_teams_subdomains_still_parse(self):
        assert parse_meeting_url("https://teams.live.com/meet/9300000000021?p=abc") == (
            "teams", "9300000000021",
        )
        assert parse_meeting_url("https://eu.teams.microsoft.com/meet/9300000000021?p=abc") == (
            "teams", "9300000000021",
        )

    def test_google_meet_itself_still_parses(self):
        assert parse_meeting_url("https://meet.google.com/abc-defg-hij") == (
            "google_meet", "abc-defg-hij",
        )


class TestTeamsThreadIdIsBounded:
    """The thread-id scan runs ``.search()`` over caller-supplied text, so the repeat is bounded
    (CodeQL py/polynomial-redos). The bound is far above any real id; what it removes is the
    quadratic retry an attacker-chosen string would otherwise buy."""

    def test_a_realistic_thread_id_parses(self):
        thread = "19:meeting_" + "M" * 90 + "@thread.v2"
        assert parse_meeting_url(f"https://teams.microsoft.com/l/meetup-join/{thread}") == (
            "teams", thread,
        )

    def test_an_adversarial_string_terminates(self):
        import time

        payload = "19:meeting_" + "a" * 40000
        start = time.monotonic()
        assert parse_meeting_url(f"https://teams.microsoft.com/l/meetup-join/{payload}") is None
        assert time.monotonic() - start < 2.0


class TestNextcloudTalk:
    def test_declared_host_call_link(self, monkeypatch):
        monkeypatch.setenv("VEXA_NEXTCLOUD_HOSTS", "cloud.example.org")
        assert parse_meeting_url("https://cloud.example.org/call/abc123xy") == ("nextcloud_talk", "abc123xy")
        assert parse_meeting_url("https://cloud.example.org/index.php/call/abc123xy/") == ("nextcloud_talk", "abc123xy")
        # Declared hosts are an operator opt-in, so the calendar scan imports them too.
        got = find_meeting_link("join: https://cloud.example.org/call/abc123xy today")
        assert got == ("nextcloud_talk", "abc123xy", "https://cloud.example.org/call/abc123xy")

    def test_non_call_path_on_declared_host_is_not_a_meeting(self, monkeypatch):
        monkeypatch.setenv("VEXA_NEXTCLOUD_HOSTS", "cloud.example.org")
        assert parse_meeting_url("https://cloud.example.org/apps/files/") is None

    def test_undeclared_host_is_never_talk(self, monkeypatch):
        monkeypatch.delenv("VEXA_NEXTCLOUD_HOSTS", raising=False)
        assert parse_meeting_url("https://cloud.example.org/call/abc123xy") is None


class TestParseTelemost:
    """Yandex Telemost: exact public hosts, one ``/j/<digits>`` join path, the digits as the id."""

    def test_canonical_link(self):
        assert parse_meeting_url("https://telemost.yandex.ru/j/12345678901234") == (
            "telemost", "12345678901234",
        )

    def test_yandex_360_host(self):
        assert parse_meeting_url("https://telemost.360.yandex.ru/j/12345678901234") == (
            "telemost", "12345678901234",
        )

    def test_trailing_slash_and_query(self):
        assert parse_meeting_url("https://telemost.yandex.ru/j/12345678901234/?utm=x") == (
            "telemost", "12345678901234",
        )

    def test_address_bar_form(self):
        assert parse_meeting_url("https://telemost.yandex.ru/@/j/12345678901234") == (
            "telemost", "12345678901234",
        )

    def test_non_join_path_rejected(self):
        assert parse_meeting_url("https://telemost.yandex.ru/") is None
        assert parse_meeting_url("https://telemost.yandex.ru/j/abc") is None

    def test_ten_digit_id_is_not_read_as_hosted_zoom(self):
        # `/j/<10-11 digits>` is also Zoom's hosted join path; on a Telemost host it is Telemost.
        assert parse_meeting_url("https://telemost.yandex.ru/j/1234567890?pwd=x") == (
            "telemost", "1234567890",
        )

    def test_look_alike_host_is_not_telemost(self):
        assert parse_meeting_url("https://telemost.yandex.ru.evil.example/j/12345678901234") is None
        assert parse_meeting_url("https://xtelemost.yandex.ru/j/12345678901234") is None

    def test_found_in_calendar_text(self):
        text = "Ссылка на встречу: https://telemost.yandex.ru/j/12345678901234, до связи"
        assert find_meeting_link(text) == (
            "telemost", "12345678901234", "https://telemost.yandex.ru/j/12345678901234",
        )
