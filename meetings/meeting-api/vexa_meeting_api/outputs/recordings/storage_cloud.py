"""What the Azure and Google stores share: a synchronous SDK run on worker threads."""
from __future__ import annotations

import asyncio


class CloudStorage:
    """What the Azure and Google stores share: every call runs the synchronous SDK in a worker thread,
    listings included (their pages are fetched while they are iterated). A missing object is
    ``KeyError(key)``; any other failure is raised, so ``exists`` never answers "absent" for a store
    that refused the question."""

    def _not_found(self) -> type[Exception]:
        raise NotImplementedError

    async def _run(self, fn):
        return await asyncio.to_thread(fn)

    async def _read(self, key: str, fn):
        try:
            return await self._run(fn)
        except self._not_found() as exc:
            raise KeyError(key) from exc

    async def _remove(self, key: str, fn) -> None:
        try:
            await self._read(key, fn)
        except KeyError:
            # Another replica's sweep, or an earlier try of this deletion, removed it first. That the
            # object was in this store at all is ``deletion.refuse_other_store``'s to say.
            pass

    #: Bytes per piece of ``open_range``. Each piece is a request of its own, so it is larger than the
    #: S3 store's, which reads one open body.
    STREAM_PIECE_BYTES = 4 * 1024 * 1024

    async def open_range(self, key: str, start: int, end: int):
        # The first piece is read HERE: a missing object or a refusal raises before a response starts.
        def upto(at: int) -> int:
            return min(at + self.STREAM_PIECE_BYTES - 1, end)

        first = await self.get_range(key, start, upto(start))

        async def pieces():
            yield first
            at = upto(start) + 1
            while at <= end:
                yield await self.get_range(key, at, upto(at))
                at = upto(at) + 1

        return pieces()

    async def list(self, prefix: str) -> list[str]:
        return [o["key"] for o in await self.list_detailed(prefix)]

    @staticmethod
    def _rows(objects) -> list[dict]:
        """``list_detailed`` rows from ``(name, size, modified datetime)`` triples."""
        return sorted(
            ({"key": name, "size": int(size or 0), "last_modified": when.timestamp() if when else 0.0}
             for name, size, when in objects),
            key=lambda o: o["key"],
        )
