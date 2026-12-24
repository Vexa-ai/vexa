"""Which stretches of a recording are silenced, and when the times are not trusted. Times here are in seconds."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from vexa_meeting_api.outputs.silence import plan

T0 = 1_790_000_000      # when the recording began


def iso(second: float) -> str:
    return datetime.fromtimestamp(T0 + second, timezone.utc).isoformat().replace("+00:00", "Z")


def line(start, end, speaker, **more) -> dict:
    return {"segment_id": f"{speaker}{start}", "start": T0 + start, "end": T0 + end, "speaker": speaker,
            "text": "words", "source": "audio", **more}


def recording(length=100, **more) -> dict:
    return {"id": 9001, "user_id": 7, "session_uid": "s", "status": "completed", "completed_at": iso(length),
            "media_files": [{"type": "audio", "format": "webm", "storage_path": "recordings/7/9001/s/audio/000000.webm", "storage_backend": "minio",
                             "capture_started_at_ms": T0 * 1000}], **more}


def media(**more) -> dict:
    return {"media_files": [{**recording()["media_files"][0], **more}]}


def times(rows, *, data=None, earlier=(), name="Ann"):
    return plan.times_of(data or {}, recording(), rows, list(earlier), name)


def kept(rows, *, length=100, wall=None, **more) -> list:
    found, refused = times(rows, **more)
    assert refused is None
    keep = plan.spans(found, length * 1000, (length if wall is None else wall) * 1000)["keep"]
    return [(round(a / 1000), round(b / 1000)) for a, b in keep]


def roster(*events, **more) -> dict:
    return {"retained_context": {
        "participants": [{"participant_key": "p1", "display_name": "Ann"}, {"participant_key": "p2", "display_name": "Bob"}],
        "speaker_events": [{"participant_key": key, "kind": f"{kind}_speaking", "at": iso(at)} for key, kind, at in events],
        **more}}


def test_only_what_others_were_heard_saying_is_kept():
    rows = [line(0, 20, "Bob"), line(30, 40, "Ann"), line(60, 80, "Bob")]
    assert kept(rows) == [(0, 20), (60, 80)]
    found, _ = times(rows)
    spans = plan.spans(found, 100_000, 100_000)
    assert spans["silenced_ms"] == pytest.approx(60_000, abs=20) and spans["others_words_ms"] == 0
    assert plan.length(spans["silence"]) + plan.length(spans["keep"]) == 100_000


def test_a_margin_around_each_of_their_times_takes_other_peoples_words_and_says_so():
    rows = [line(0, 50, "Bob"), line(20, 25, "Ann")]
    assert kept(rows) == [(0, 17), (28, 50)]
    found, _ = times(rows)
    assert plan.spans(found, 100_000, 100_000)["others_words_ms"] == pytest.approx(11_000, abs=20)


def test_a_line_of_nobody_may_be_theirs():
    assert kept([line(0, 50, "Bob"), line(20, 25, None), line(60, 61, "Ann")]) == [(0, 17), (28, 50)]


def test_an_earlier_transcript_that_heard_them_elsewhere_counts():
    rows = [line(0, 50, "Bob"), line(80, 81, "Ann")]
    assert kept(rows, earlier=[line(20, 25, "Ann"), line(5, 9, "Bob")]) == [(0, 17), (28, 50)]
    assert kept(rows, earlier=[line(20, 25, None)]) == [(0, 17), (28, 50)]


def test_when_the_page_showed_them_speaking_counts():
    data = roster(("p1", "started", 20), ("p2", "started", 22), ("p1", "stopped", 25))
    assert kept([line(0, 50, "Bob")], data=data) == [(0, 17), (28, 50)]
    assert times([line(0, 50, "Bob")], data=data)[0]["speaker_events"] == "complete"


@pytest.mark.parametrize("events,keep", [
    ([("p1", "started", 20)], [(0, 17)]),                               # no end: to the end of the recording
    ([("p1", "stopped", 25)], [(28, 50)]),                              # no start: from the beginning
    ([("p1", "started", 10), ("p1", "started", 20), ("p1", "stopped", 25)], [(0, 7), (28, 50)])])
def test_an_event_that_was_not_kept_widens_what_is_silenced(events, keep):
    data = roster(*events, truncated=True)
    assert kept([line(0, 50, "Bob")], data=data) == keep
    assert times([line(0, 50, "Bob")], data=data)[0]["speaker_events"] == "partial"


def test_sound_the_bot_did_not_transcribe_may_be_theirs():
    data = {"transcript_gaps": [{"start": T0 + 20, "end": T0 + 25}, {"start": T0 + 40, "end": T0 + 41, "speaker": "Bob"}]}
    assert kept([line(0, 50, "Bob"), line(80, 81, "Ann")], data=data) == [(0, 17), (28, 50)]


def test_a_chat_message_is_not_speech():
    chat = line(20, 20, "Ann", source="chat")
    assert times([line(0, 50, "Bob"), chat]) == (None, "no_speaker_times")
    assert kept([line(0, 50, "Bob"), line(80, 81, "Ann"), chat]) == [(0, 50)]


def test_what_the_file_is_shorter_by_widens_to_the_left():
    """Ten seconds of sound may be missing before the person speaks: they are then heard ten seconds earlier."""
    rows = [line(0, 50, "Bob"), line(30, 35, "Ann")]
    assert kept(rows, length=100, wall=110) == [(0, 17), (38, 50)]


@pytest.mark.parametrize("length,wall,lines", [
    (100, 121, []), (100, 96, []),                      # far shorter or longer than the time the bot was recording
    (100, 100, [line(130, 140, "Bob")]), (100, 100, [line(-60, -50, "Bob")])])
def test_a_length_that_does_not_fit_the_clock_is_not_cut(length, wall, lines):
    found, _ = times([line(10, 20, "Ann"), *lines])
    with pytest.raises(plan.ClockMismatch):
        plan.spans(found, length * 1000, wall * 1000)


def test_times_from_some_start_of_their_own_are_not_trusted():
    offset = {"start": 3, "end": 4, "speaker": "Bob", "text": "w"}
    assert times([line(10, 20, "Ann"), offset]) == (None, "transcript_clock_unknown")
    assert times([line(10, 20, "Ann")], earlier=[offset]) == (None, "transcript_clock_unknown")


def test_the_times_have_no_name():
    found, _ = times([line(0, 50, "Bob"), line(60, 65, "Ann")], data=roster(("p1", "started", 60)))
    assert "Ann" not in repr(found) and "Bob" not in repr(found) and "p1" not in repr(found)


@pytest.mark.parametrize("change,reason", [
    ({"status": "in_progress"}, "recording_unfinished"), ({"media_files": []}, "recording_unfinished"),
    ({"incomplete": True}, "recording_incomplete"), ({"gaps": [{"start_ms": 1, "end_ms": 2}]}, "recording_incomplete"),
    (media(parts=[{"chunk_seq": 0}, {"chunk_seq": 4}]), "recording_incomplete"),
    (media(capture_started_at_ms=None), "recording_clock_unknown"), ({"completed_at": None}, "recording_clock_unknown"),
    (media(type="hls"), "recording_has_video"), (media(type="video"), "recording_has_video"),
    (media(format="mkv"), "recording_format"),
    (media(storage_path="elsewhere/a.webm"), "recording_place_unknown"), ({"user_id": None}, "recording_place_unknown"), (media(storage_backend="azure"), "recording_in_another_store")])
def test_a_recording_that_cannot_be_cut_is_refused(change, reason):
    assert plan.recording_refusal({**recording(), **change}, "s3") == reason


def test_one_recording_of_one_bot_is_needed():
    both = [line(0, 1, "Ann", session_uid="a"), line(5, 6, "Bob", session_uid="b")]
    assert plan.the_recording({"recordings": []}, [], "s3")[1] == "no_recording"
    assert plan.the_recording({"recordings": [recording(deletion_pending=True)]}, [], "s3")[1] == "no_recording"
    assert plan.the_recording({"recordings": [recording(), recording()]}, [], "s3")[1] == "several_recordings"
    assert plan.the_recording({"recordings": [recording()]}, both, "s3")[1] == "several_recordings"
    assert plan.the_recording({"recordings": [recording()]}, both[:1], "s3") == (recording(), None)


def test_two_peoples_times_are_both_silenced():
    first, _ = times([line(0, 50, "Bob"), line(10, 12, "Ann"), line(60, 90, "Cy")])
    second, _ = times([line(0, 50, "Bob"), line(60, 90, "Cy")], name="Cy")
    both = plan.merge_times(first, second)
    keep = plan.spans(both, 100_000, 100_000)["keep"]
    assert [(round(a / 1000), round(b / 1000)) for a, b in keep] == [(0, 7), (15, 50)]


def test_without_takes_every_hole():
    assert plan.without([[0, 10], [20, 30]], [[2, 3], [5, 22], [29, 40]]) == [[0, 2], [3, 5], [22, 29]]
    assert plan.without([[0, 10]], [[0, 10]]) == [] and plan.without([[0, 10]], []) == [[0, 10]]
