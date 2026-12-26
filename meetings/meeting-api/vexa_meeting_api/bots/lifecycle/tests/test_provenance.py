"""Producer-owned service facts for the hosted billing boundary (#984)."""

from vexa_meeting_api.bots.lifecycle.provenance import build_service_provenance


def meeting(
    *,
    provider="vexa",
    segments=2,
    transitions=None,
    stt_fault=None,
):
    data = {
        "transcribe_enabled": provider != "none",
        "transcription_provider": provider,
        "segments_captured": segments,
        "status_transition": transitions
        or [
            {"to": "joining", "timestamp": "2026-07-28T10:00:00Z", "timestamp_source": "producer"},
            {"to": "active", "timestamp": "2026-07-28T10:05:00Z", "timestamp_source": "producer"},
            {"to": "completed", "timestamp": "2026-07-28T10:30:00Z", "timestamp_source": "producer"},
        ],
        # Seed secrets in the producer record: no value may cross the public fact block.
        "transcription_service_url": "https://secret.example.test/v1/audio",
        "transcription_service_token": "do-not-serialize",
    }
    if stt_fault is not None:
        data["stt_fault"] = stt_fault
    return {"status": transitions[-1]["to"] if transitions else "completed", "data": data}


def test_vexa_service_uses_admitted_to_departed_runtime_and_observed_output():
    assert build_service_provenance(meeting()) == {
        "bot_admitted_at": "2026-07-28T10:05:00Z",
        "bot_departed_at": "2026-07-28T10:30:00Z",
        "bot_outcome": "served",
        "transcription_provider": "vexa",
        "transcription_outcome": "served",
        "lifecycle_contract_version": "2026-07-28",
    }


def test_customer_endpoint_is_distinct_and_never_leaks_configuration():
    provenance = build_service_provenance(meeting(provider="customer"))

    assert provenance["transcription_provider"] == "customer"
    serialized = repr(provenance)
    assert "secret.example.test" not in serialized
    assert "do-not-serialize" not in serialized


def test_never_admitted_is_explicit_and_has_no_runtime():
    transitions = [
        {"to": "joining", "timestamp": "2026-07-28T10:00:00Z", "timestamp_source": "producer"},
        {"to": "awaiting_admission", "timestamp": "2026-07-28T10:01:00Z", "timestamp_source": "producer"},
        {"to": "failed", "timestamp": "2026-07-28T10:10:00Z", "timestamp_source": "producer"},
    ]

    provenance = build_service_provenance(
        meeting(provider="vexa", segments=0, transitions=transitions),
    )

    assert provenance["bot_outcome"] == "never_admitted"
    assert provenance["bot_admitted_at"] is None
    assert provenance["bot_departed_at"] is None
    assert provenance["transcription_outcome"] == "no_output"


def test_disabled_and_failed_transcription_are_not_reported_as_served():
    disabled = build_service_provenance(meeting(provider="none", segments=0))
    failed = build_service_provenance(
        meeting(provider="vexa", segments=0, stt_fault={"total": 2}),
    )

    assert disabled["transcription_outcome"] == "disabled"
    assert failed["transcription_outcome"] == "failed"


def test_legacy_meeting_without_frozen_provider_stays_unresolved():
    legacy = meeting()
    del legacy["data"]["transcription_provider"]

    assert build_service_provenance(legacy) is None


def test_admitted_legacy_session_without_producer_timestamps_stays_unresolved():
    legacy = meeting()
    for transition in legacy["data"]["status_transition"]:
        transition["timestamp_source"] = "receiver"

    assert build_service_provenance(legacy) is None


def test_continued_meeting_uses_latest_session_runtime_not_prior_cycle():
    continued = meeting(
        transitions=[
            {"to": "active", "timestamp": "2026-07-28T09:00:00Z", "timestamp_source": "producer"},
            {"to": "completed", "timestamp": "2026-07-28T09:30:00Z", "timestamp_source": "producer"},
            {"to": "joining", "timestamp": "2026-07-28T10:00:00Z", "timestamp_source": "producer"},
            {"to": "active", "timestamp": "2026-07-28T10:05:00Z", "timestamp_source": "producer"},
            {"to": "completed", "timestamp": "2026-07-28T10:20:00Z", "timestamp_source": "producer"},
        ],
    )

    provenance = build_service_provenance(continued)

    assert provenance["bot_admitted_at"] == "2026-07-28T10:05:00Z"
    assert provenance["bot_departed_at"] == "2026-07-28T10:20:00Z"


def test_continued_meeting_never_admitted_does_not_reuse_prior_runtime():
    continued = meeting(
        segments=0,
        transitions=[
            {"to": "active", "timestamp": "2026-07-28T09:00:00Z", "timestamp_source": "producer"},
            {"to": "completed", "timestamp": "2026-07-28T09:30:00Z", "timestamp_source": "producer"},
            {"to": "joining", "timestamp": "2026-07-28T10:00:00Z", "timestamp_source": "producer"},
            {"to": "failed", "timestamp": "2026-07-28T10:02:00Z", "timestamp_source": "producer"},
        ],
    )

    provenance = build_service_provenance(continued)

    assert provenance["bot_outcome"] == "never_admitted"
    assert provenance["bot_admitted_at"] is None
    assert provenance["bot_departed_at"] is None


# ── VEXA_TRANSCRIPTION_OUTCOME_PARTIAL: a transcript with a fault is partial ─────────────────

import pytest  # noqa: E402

from vexa_meeting_api.bots.lifecycle.provenance import (  # noqa: E402
    settle_finalize_retry_data,
    transcription_outcome_of,
)


@pytest.fixture
def partial_on(monkeypatch):
    monkeypatch.setenv("VEXA_TRANSCRIPTION_OUTCOME_PARTIAL", "true")


def test_without_the_setting_any_fault_reads_failed_and_gaps_change_nothing():
    fault = {"total": 1}
    assert transcription_outcome_of("vexa", {"segments_captured": 3, "stt_fault": fault}) == "failed"
    assert transcription_outcome_of("vexa", {"segments_captured": 3, "transcript_gaps": [{"start": 0, "end": 1}]}) == "served"
    assert settle_finalize_retry_data("completed", {"transcript_finalize_failed": True}, 4, "t") is None


def test_segments_with_an_stt_fault_are_partial_not_failed(partial_on):
    one_refused_chunk = {"total": 1, "kinds": [{"kind": "unavailable", "count": 1, "status": 503}]}
    provenance = build_service_provenance(meeting(segments=296, stt_fault=one_refused_chunk))
    assert provenance["transcription_outcome"] == "partial"


def test_no_segments_with_an_stt_fault_is_failed():
    provenance = build_service_provenance(meeting(segments=0, stt_fault={"total": 3}))
    assert provenance["transcription_outcome"] == "failed"


def test_no_segments_and_no_fault_is_no_output():
    provenance = build_service_provenance(meeting(segments=0))
    assert provenance["transcription_outcome"] == "no_output"


def test_segments_and_no_fault_is_served():
    assert build_service_provenance(meeting(segments=5))["transcription_outcome"] == "served"


def test_outcome_table(partial_on):
    vexa = "vexa"
    cases = [
        ({"segments_captured": 3}, "served"),
        ({"segments_captured": 3, "stt_fault": {"total": 1}}, "partial"),
        ({"segments_captured": 3, "transcript_finalize_failed": True}, "partial"),
        ({"segments_captured": 3, "transcript_gaps": [{"start": 1, "end": 2, "reason": "x"}]}, "partial"),
        ({"segments_captured": 3, "transcript_gaps": []}, "served"),
        ({"segments_captured": 3, "transcript_finalize_failed": False}, "served"),
        ({"segments_captured": 0, "stt_fault": {"total": 1}}, "failed"),
        ({"segments_captured": 0, "transcript_finalize_failed": True}, "failed"),
        ({"segments_captured": 0}, "no_output"),
        ({}, "no_output"),
        ({"segments_captured": "garbage", "stt_fault": {"total": 1}}, "failed"),
    ]
    for data, want in cases:
        assert transcription_outcome_of(vexa, data) == want, (data, want)
    assert transcription_outcome_of("none", {"segments_captured": 3, "stt_fault": {"total": 1}}) == "disabled"


def test_a_delivered_transcript_never_reads_failed(partial_on):
    """The class guard: for every combination of faults, a run with segments > 0 is never failed."""
    import itertools

    faults = [None, {"total": 1}]
    finals = [None, True, False]
    gaps = [None, [], [{"start": 0, "end": 1, "reason": "r"}]]
    for fault, fin, gap, seg in itertools.product(faults, finals, gaps, [1, 2, 296]):
        data = {"segments_captured": seg}
        if fault is not None:
            data["stt_fault"] = fault
        if fin is not None:
            data["transcript_finalize_failed"] = fin
        if gap is not None:
            data["transcript_gaps"] = gap
        assert transcription_outcome_of("vexa", data) in ("served", "partial"), data


def test_finalize_retry_success_clears_the_flag_and_re_derives_the_outcome(partial_on):
    row = meeting(segments=0)
    row["data"]["transcript_finalize_failed"] = True
    row["data"]["service_provenance"] = build_service_provenance(row)
    assert row["data"]["service_provenance"]["transcription_outcome"] == "failed"

    settled = settle_finalize_retry_data("completed", row["data"], 42, "2026-06-20T10:00:00Z")

    assert "transcript_finalize_failed" not in settled
    assert settled["segments_captured"] == 42
    assert settled["transcript_finalize_retried_at"] == "2026-06-20T10:00:00Z"
    assert settled["service_provenance"]["transcription_outcome"] == "served"
    assert settled["service_provenance"]["transcription_outcome_was"] == "failed"
    # The input row is not mutated in place.
    assert row["data"]["transcript_finalize_failed"] is True


def test_finalize_retry_leaves_an_unflagged_row_alone(partial_on):
    row = meeting(segments=3)
    assert settle_finalize_retry_data("completed", row["data"], 3, "t") is None
    row["data"]["transcript_finalize_failed"] = False
    assert settle_finalize_retry_data("completed", row["data"], 3, "t") is None


# ── A stretch answered with no text is no gap in the service ─────────────────────────────────────

ANSWERED_WITHOUT_TEXT = [
    {"start": 10.0, "end": 12.5, "reason": "voice heard, no text kept"},
    {"start": 20.0, "end": 21.5, "reason": "voice heard, its text cut as over silence"},
]


def test_stretches_answered_with_no_text_alone_leave_the_outcome_served(partial_on):
    data = {"segments_captured": 3, "transcript_gaps": ANSWERED_WITHOUT_TEXT}
    assert transcription_outcome_of("vexa", data) == "served"
    row = meeting(segments=3)
    row["data"]["transcript_gaps"] = ANSWERED_WITHOUT_TEXT
    assert build_service_provenance(row)["transcription_outcome"] == "served"


def test_beside_audio_never_transcribed_the_outcome_is_partial_as_before(partial_on):
    lost = {"start": 30.0, "end": 31.0, "reason": "held-audio bound"}
    data = {"segments_captured": 3, "transcript_gaps": ANSWERED_WITHOUT_TEXT + [lost]}
    assert transcription_outcome_of("vexa", data) == "partial"


def test_without_the_setting_they_change_nothing_either():
    data = {"segments_captured": 3, "transcript_gaps": ANSWERED_WITHOUT_TEXT}
    assert transcription_outcome_of("vexa", data) == "served"
    assert transcription_outcome_of("vexa", {"segments_captured": 0, "transcript_gaps": ANSWERED_WITHOUT_TEXT}) == "no_output"
