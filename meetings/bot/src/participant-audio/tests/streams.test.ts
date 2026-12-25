/** One person, one stream; what is not known stays unattributed. */
import { ParticipantStreams } from '../streams.js';

let failed = 0;
const check = (name: string, ok: boolean, detail: unknown = ''): void => {
  console.log(`  ${ok ? '✅' : '❌'} ${name}${ok ? '' : ` — ${JSON.stringify(detail)}`}`);
  if (!ok) failed++;
};

const placer = (s: ParticipantStreams) => (channel: number, name: string | undefined, tsMs: number) =>
  s.place({ channel, name, nameSource: 'inferred', tsMs });

{ // Zoom: a track is a person.
  const s = new ParticipantStreams(false), place = placer(s);
  const a = place(0, undefined, 0);
  check('zoom: an unnamed track is one person without a name',
    a.news.length === 1 && a.news[0].type === 'stream_opened' && a.news[0].attribution === 'person' && a.news[0].name === null, a);
  const b = place(0, 'Anna', 256);
  check('zoom: the name comes later on the same stream', b.stream === a.stream && b.news[0]?.type === 'stream_named' && b.news[0].name === 'Anna', b);
  const c = place(0, 'Bo', 512);
  check('zoom: a correction names the previous one', c.news[0]?.type === 'stream_named' && c.news[0].previous === 'Anna', c);
  check('zoom: a frame without a name keeps the name', place(0, undefined, 768).news.length === 0 && s.open()[0].name === 'Bo');
  check('zoom: the participant id never changes', s.open()[0].participant_id === 'p1');
  check('zoom: another track is another person', place(1, 'Bo', 768).stream !== a.stream);
  check('zoom: the sequence counts frames of one stream', place(0, 'Bo', 1024).sequence === 4);
}
{ // Google Meet: tracks change speakers.
  const s = new ParticipantStreams(true), place = placer(s);
  const anna = place(0, 'Anna', 0);
  const bo = place(0, 'Bo', 1000);
  check('meet: a track that passes on changes the stream', bo.stream !== anna.stream);
  check('meet: a person keeps the stream on another track', place(2, 'Anna', 5000).stream === anna.stream);
  const unknown = place(1, undefined, 5000);
  const opened = unknown.news[0];
  check('meet: no single name goes to an unattributed stream',
    opened?.type === 'stream_opened' && opened.attribution === 'unattributed' && opened.participant_id === null && opened.name === null, opened);
  check('meet: each track has its own unattributed stream', place(0, undefined, 5000).stream !== unknown.stream);
  const second = place(1, 'Anna', 5100);
  check('meet: a second track under a name in use is not that person', second.stream === unknown.stream, second);
  check('meet: the name is free again after a pause', place(1, 'Anna', 6000).stream === anna.stream);
}
{ // A source that names people itself.
  const s = new ParticipantStreams(true);
  const from = (key: string, name: string, channel: number) => s.place({ channel, key, name, nameSource: 'platform', tsMs: 0 });
  const a = from('u1', 'Anna', 0), b = from('u2', 'Anna', 1);
  check('platform: two people with one name are two streams', a.stream !== b.stream);
  check('platform: the source of the name is said', a.news[0]?.name_source === 'platform', a.news);
  const c = from('u1', 'Anna B', 5);
  check('platform: a new name or channel keeps the stream', c.stream === a.stream && c.news[0]?.type === 'stream_named' && c.news[0].name_source === 'platform', c);
  const closed = s.closeOut({ isOut: ({ key }) => key === 'u2', closedFor: undefined }, 1);
  check('platform: a refusal ends the stream of that key only', closed.length === 1 && closed[0].stream === b.stream, closed);
}
{ // A refusal.
  const s = new ParticipantStreams(true), place = placer(s);
  const anna = place(0, 'Anna', 0).stream;
  const unknown = place(1, undefined, 0).stream;
  const bo = place(2, 'Bo', 0).stream;
  const closed = s.closeOut({ isOut: ({ name }) => name !== 'Bo', closedFor: undefined }, 100);
  check('refused and unknown streams end', JSON.stringify(closed.map((c) => c.stream)) === JSON.stringify([anna, unknown]), closed);
  check('the reason and the time are said', closed.every((c) => c.reason === 'participant_refused' && c.at_ms === 100), closed);
  check('nothing about the person is said', !JSON.stringify(closed).includes('Anna'));
  check('the others stay open', s.open().length === 1 && s.open()[0].stream === bo);
}
if (failed) process.exit(1);
