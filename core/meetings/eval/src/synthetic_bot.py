#!/usr/bin/env python3
"""synthetic_bot — write transcript segments into Redis exactly as a meeting bot's sink does
(``transcript-redis.ts``: signed XADD on ``transcription_segments``, then PUBLISH the bot's own live
frame on ``tc:meeting:{id}:mutable``), so the Speed-side hops (Redis → gateway → WS client, and the
collector) can be timed with ``hop_clock.py`` without a meeting, speakers or STT.

Each segment's end time is stamped at the moment it is published, so ``end → published`` is ~0 and
every later hop is the platform-independent cost. Runs inside the meeting-api image (it mints the
MeetingToken with the deployment's ADMIN_TOKEN, the way bot_spawn does):

  python synthetic_bot.py --redis $REDIS_URL --meeting-id 3 --user-id 1 --native-id abc-defg-hij \\
      --platform google_meet --speakers 2 --duration 300 [--load-meetings 0]

``--load-meetings N`` adds N more meetings' worth of the same traffic on the shared stream (signed for
their own meeting ids), to see whether the collector keeps up when many bots write at once.
"""
import argparse, asyncio, json, random, time, uuid
from datetime import datetime, timezone

ap = argparse.ArgumentParser()
ap.add_argument("--redis", required=True)
ap.add_argument("--meeting-id", type=int, required=True)
ap.add_argument("--user-id", type=int, required=True)
ap.add_argument("--native-id", required=True)
ap.add_argument("--platform", default="google_meet")
ap.add_argument("--speakers", type=int, default=2)
ap.add_argument("--duration", type=float, default=300)
ap.add_argument("--draft-every", type=float, default=1.0, help="s between draft updates of one utterance")
ap.add_argument("--load-meetings", type=int, default=0)
a = ap.parse_args()


def iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).isoformat().replace("+00:00", "Z")


async def one_meeting(r, meeting_id: int, live: bool, stop_at: float) -> int:
    from meeting_api.meeting_token import mint_meeting_token
    from meeting_api.collector.segment_entry import signed_entry

    token = mint_meeting_token(meeting_id, a.user_id, a.platform, a.native_id, session_uid=str(uuid.uuid4()))
    sent = 0

    async def publish(seg: dict) -> None:
        nonlocal sent
        payload = json.dumps({"type": "transcription", "meeting_id": meeting_id,
                              "native_meeting_id": a.native_id, "segments": [seg]})
        await r.xadd("transcription_segments", signed_entry(token, payload))
        await r.publish(f"tc:meeting:{meeting_id}:mutable",
                        json.dumps({"type": "transcript", "meeting": {"id": meeting_id}, "segment": seg}))
        sent += 1

    async def speaker(k: int) -> None:
        name = f"Speaker {chr(65 + k)}"
        await asyncio.sleep(random.uniform(0, 3))
        while time.time() < stop_at:
            start = time.time()
            length = random.uniform(4, 14)
            sid = f"syn-{meeting_id}-{k}-{uuid.uuid4().hex[:8]}"
            words = 0
            while time.time() - start < length:  # drafts while the utterance grows
                await asyncio.sleep(a.draft_every)
                words += 3
                now = time.time()
                await publish({"segment_id": sid, "start": start, "end": now, "text": "word " * words,
                               "speaker": name, "completed": False, "language": "en",
                               "absolute_start_time": iso(start), "absolute_end_time": iso(now)})
            now = time.time()
            await publish({"segment_id": sid, "start": start, "end": now, "text": "word " * words,
                           "speaker": name, "completed": True, "language": "en",
                           "absolute_start_time": iso(start), "absolute_end_time": iso(now)})
            await asyncio.sleep(random.uniform(1, 4))

    await asyncio.gather(*(speaker(k) for k in range(a.speakers)))
    return sent


async def main() -> None:
    import redis.asyncio as aioredis

    r = aioredis.from_url(a.redis)
    stop_at = time.time() + a.duration
    ids = [a.meeting_id] + [a.meeting_id + 100000 + i for i in range(a.load_meetings)]
    counts = await asyncio.gather(*(one_meeting(r, m, m == a.meeting_id, stop_at) for m in ids))
    print(f"published {sum(counts)} entries over {len(ids)} meeting(s) in {a.duration:.0f}s "
          f"({sum(counts) / a.duration:.1f}/s)")
    await r.aclose()


asyncio.run(main())
