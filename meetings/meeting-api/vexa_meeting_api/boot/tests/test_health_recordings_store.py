"""/health's ``object_storage`` row is about the store recordings go to."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from vexa_meeting_api.machinery.infra import config_preflight as cp
from vexa_meeting_api import create_app

S3_KEYS = ("MINIO_ACCESS_KEY", "MINIO_SECRET_KEY")
CLOUD_KEYS = ("STORAGE_BACKEND", "AZURE_STORAGE_CONNECTION_STRING", "AZURE_STORAGE_ACCOUNT_URL", "GCS_BUCKET")


def _row(monkeypatch, **settings):
    for key in (*S3_KEYS, *CLOUD_KEYS, "TRANSCRIPTION_SERVICE_URL", "TRANSCRIPTION_SERVICE_TOKEN"):
        monkeypatch.delenv(key, raising=False)
    for key, value in settings.items():
        monkeypatch.setenv(key, value)
    return TestClient(create_app()).get("/health").json()["capabilities"]["object_storage"]


@pytest.mark.parametrize("store,settings", [
    ("azure", {"AZURE_STORAGE_ACCOUNT_URL": "https://acct.blob.core.windows.net"}),
    ("azure", {"AZURE_STORAGE_CONNECTION_STRING": "UseDevelopmentStorage=true"}),
    ("gcs", {"GCS_BUCKET": "tapes"}),
])
def test_a_cloud_store_is_reported_from_its_own_settings(monkeypatch, store, settings):
    row = _row(monkeypatch, STORAGE_BACKEND=store, **settings)
    assert row == {"state": cp.CONFIGURED, "store": store}


@pytest.mark.parametrize("store", ["azure", "gcs"])
def test_s3_keys_do_not_make_a_cloud_store_configured(monkeypatch, store):
    row = _row(monkeypatch, STORAGE_BACKEND=store, MINIO_ACCESS_KEY="k", MINIO_SECRET_KEY="s")
    assert row == {"state": cp.NOT_CONFIGURED, "store": store}


@pytest.mark.parametrize("backend", [{}, {"STORAGE_BACKEND": "minio"}, {"STORAGE_BACKEND": "s3"}])
def test_the_s3_row_is_the_declared_one(monkeypatch, backend):
    assert _row(monkeypatch, **backend) == {"state": cp.NOT_CONFIGURED}
    assert _row(monkeypatch, **backend, MINIO_ACCESS_KEY="k", MINIO_SECRET_KEY="s") == {
        "state": cp.CONFIGURED}


@pytest.mark.parametrize("store,settings", [
    ("azure", {"AZURE_STORAGE_ACCOUNT_URL": "https://acct.blob.core.windows.net"}),
    ("gcs", {"GCS_BUCKET": "tapes"}),
])
def test_the_boot_log_says_what_health_says(store, settings, caplog):
    from vexa_meeting_api.boot.health_rows import capability_rows

    required = {e["key"]: "x" * 40 for e in cp.load_declaration()["keys"] if e.get("class") == "required-explicit"}
    with caplog.at_level("INFO"):
        cp.preflight({**required, "STORAGE_BACKEND": store, **settings}, capability_rows)
    assert f"capability object_storage: {cp.CONFIGURED}" in caplog.text
