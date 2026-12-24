"""The runtime, as this service asks it: start, look at and remove one workload (runtime.v1).

Every folder of `bots` that starts or stops anything goes through here.
"""
from vexa_meeting_api.bots.workloads.errors import QuotaExceeded, SpawnFailed, WorkloadUnknown
from vexa_meeting_api.bots.workloads.fakes import FakeRuntimeClient
from vexa_meeting_api.bots.workloads.http import HttpRuntimeClient, runtime_caller_headers
from vexa_meeting_api.bots.workloads.ports import RuntimeClient

__all__ = [
    "FakeRuntimeClient",
    "HttpRuntimeClient",
    "QuotaExceeded",
    "RuntimeClient",
    "SpawnFailed",
    "WorkloadUnknown",
    "runtime_caller_headers",
]
