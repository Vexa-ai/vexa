"""What webhooks needs from outside: something that POSTs, and somewhere to keep a person's delivery history."""
from __future__ import annotations

from typing import Any, Awaitable, Callable, Dict, List, Protocol

# POST `body` with `headers` to `url`; the answer has a `.status_code`. Raising means "could not reach it".
Transport = Callable[[str, bytes, Dict[str, str]], Awaitable[Any]]


class DeliveryLedger(Protocol):
    """A person's recent delivery outcomes, newest first, capped per person."""

    async def record(self, user_id: Any, record: Dict[str, Any]) -> None: ...

    async def list(self, user_id: Any, limit: int = ...) -> List[Dict[str, Any]]: ...
