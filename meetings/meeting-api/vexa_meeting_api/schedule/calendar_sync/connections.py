"""Which people have a calendar connected, asked of admin-api.

``fetch_configs`` asks admin-api's internal edge (X-Internal-Secret) which users have a feed
connected, page by page — the secret URL crosses only this internal hop. An answer it cannot rely on
raises ``CalendarConfigsUnavailable``, so a failed lookup never reads as "no feed connected".
"""
from __future__ import annotations

from typing import Optional

#: Users asked for per page of calendar configs.
CONFIGS_PAGE_USERS = 200


class CalendarConfigsUnavailable(RuntimeError):
    """admin-api did not answer which calendars are connected. ``reason`` is one fixed word, safe to
    log: no address, credential, response body or underlying exception text."""

    def __init__(self, reason: str):
        self.reason = reason
        super().__init__(f"calendar configs unavailable ({reason})")


async def fetch_configs(admin_api_url: str, internal_secret: str,
                        *, user_id: Optional[int] = None, timeout_s: float = 10.0) -> list[dict]:
    """``[{user_id, ics_url, auto_join}]`` from admin-api's internal calendar-configs edge, every
    page of it. ``[]`` means no user has a feed; anything short of the whole answer raises
    ``CalendarConfigsUnavailable``. An admin-api that does not page answers everything at once, with
    no ``next_cursor``. ``user_id`` asks for that one person's; an admin-api that does not know the filter
    answers everybody's, which the caller still selects from."""
    import httpx

    if not (admin_api_url and internal_secret):
        raise CalendarConfigsUnavailable("not_configured")
    url = f"{admin_api_url.rstrip('/')}/internal/calendar-configs"
    one = {} if user_id is None else {"user_id": user_id}
    params: dict = {"limit": CONFIGS_PAGE_USERS, **one}
    configs: list[dict] = []
    seen: set[str] = set()
    try:
        async with httpx.AsyncClient(timeout=timeout_s) as client:
            while True:
                resp = await client.get(url, headers={"X-Internal-Secret": internal_secret},
                                        params=params)
                if resp.status_code in (401, 403):
                    raise CalendarConfigsUnavailable("refused")
                if resp.status_code != 200:
                    raise CalendarConfigsUnavailable("upstream_status")
                body = resp.json()
                page = body.get("configs") if isinstance(body, dict) else None
                if not isinstance(page, list):
                    raise CalendarConfigsUnavailable("response_shape")
                configs.extend(page)
                cursor = body.get("next_cursor")
                if cursor is None:
                    return configs
                if not isinstance(cursor, str) or not cursor or cursor in seen:
                    raise CalendarConfigsUnavailable("response_shape")
                seen.add(cursor)
                params = {"limit": CONFIGS_PAGE_USERS, "cursor": cursor, **one}
    except CalendarConfigsUnavailable:
        raise
    except ValueError:  # the body is not JSON
        raise CalendarConfigsUnavailable("response_shape") from None
    except Exception:
        raise CalendarConfigsUnavailable("unreachable") from None


def active_configs(configs: Optional[list], user_id: int,
                   calendar_id: Optional[str] = None) -> list[dict]:
    """This user's LIVE calendar connections — a TOMBSTONE is never one.

    A deleted connection still gets synced by the BACKGROUND sweep (an empty feed, so ``sync_user``
    strips its sources and retires the rows only it managed), but it is not something the user can
    sync on demand and it is not part of any roster they may read back: they removed it. For a
    user whose only connections are deleted, ``POST /user/calendar/sync`` answers ``404`` (no active
    feed) and names none of them.

    A PAUSED connection is NOT a tombstone: the user still has it, the panel still lists it, and
    syncing it is how a pause takes effect. Only ``deleted`` is excluded.
    """
    return [
        cfg for cfg in configs or []
        if cfg.get("user_id") == user_id
        and not cfg.get("deleted")
        and (calendar_id is None or cfg.get("calendar_id") == calendar_id)
    ]
