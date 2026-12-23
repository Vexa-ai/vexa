"""The ``capabilities`` rows of /health, read without stopping the event loop.

``declared_settings.capability_health`` is synchronous, and when a cached verdict is past its
``ttl_s`` it probes the capability's endpoint: a metered STT round trip of up to ``timeout_s``
seconds. It runs here on a thread of its own, one read at a time, so any number of polls share one
probe. A poll waits ``WAIT_S`` for it and then answers with the rows read before; the next poll
carries the new verdict.

``object_storage`` is declared on the S3-compatible store's keys. When recordings go to Azure or
Google (``STORAGE_BACKEND``), the row is read from that store's own settings instead and names it. As
for S3, ``configured`` means the settings are there, not that the store accepted them.
"""
from __future__ import annotations

import asyncio
import os
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Mapping, Optional

from vexa_meeting_api.machinery.infra import declared_settings
from vexa_meeting_api.outputs.recordings.storage_keys import store_of

#: How long a poll waits for a running probe. Under the chart's 5 s probe timeout.
WAIT_S = 1.0


def capability_rows(env: Optional[Mapping[str, str]] = None, force_probe: bool = False) -> dict:
    env = os.environ if env is None else env
    rows = declared_settings.capability_health(env, force_probe=force_probe)
    store = store_of(env.get("STORAGE_BACKEND"))
    if store != "s3":
        keys = {"azure": ("AZURE_STORAGE_CONNECTION_STRING", "AZURE_STORAGE_ACCOUNT_URL"),
                "gcs": ("GCS_BUCKET",)}[store]
        is_set = any((env.get(key) or "").strip() for key in keys)
        rows["object_storage"] = {
            "state": declared_settings.CONFIGURED if is_set else declared_settings.NOT_CONFIGURED,
            "store": store,
        }
    return rows


class CapabilityRows:
    def __init__(self) -> None:
        self._thread: Optional[ThreadPoolExecutor] = None
        self._reading: Optional[Future] = None
        self._last: Optional[dict] = None

    async def read(self) -> dict:
        if self._thread is None:
            self._thread = ThreadPoolExecutor(max_workers=1, thread_name_prefix="capability-rows")
        if self._reading is None or self._reading.done():
            self._reading = self._thread.submit(capability_rows)
        reading = self._reading
        # With no rows yet there is nothing else to answer with, so the first poll waits it out.
        await asyncio.wait({asyncio.wrap_future(reading)}, timeout=None if self._last is None else WAIT_S)
        if reading.done():
            self._last = reading.result()
        return self._last
