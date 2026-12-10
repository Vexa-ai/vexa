import { expect, mock, test } from 'claude-code/testing'

import { BRAIN_URL, brainUrl, jobWake, jobsFileId, jobsIn } from '../hooks/pairing'

// PATH B, «ROUTED LIVE» (Flywheel framework M1, check 4): when the founder answers in his inbox, the Brain moves a job to
// waiting for a desk role; vexa-link --jobs appends {type:"job", chat, role, job, rev, title, ts} to its own file,
// jobs.jsonl, and only the chat named by `chat` (the session holding the role) wakes, naming the job. Two chats share it here.

const HOME = '/home/u'
const LINK = `${HOME}/.vexa/link`
const A = 'aaaaaaaa-0000-4000-8000-00000000000a'
const B = 'bbbbbbbb-0000-4000-8000-00000000000b'
const J1 = '11111111-1111-4111-8111-111111111111'
const J2 = '22222222-2222-4222-8222-222222222222'
const job = (chat: string, role: string, id: string, title: string, ts = 1, rev = 2) => JSON.stringify({ type: 'job', chat, role, job: id, rev, title, ts })
const head = (id: string) => JSON.stringify({ type: 'jobs-file', id, ts: 1 })
const SPOOL = [
  head('f1'),
  job(A, 'obj-flywheel-framework', J1, 'Answer the founder: approve M1 scope'),
  job(B, 'fw-desk', J2, 'Desk job for B'),
  job(A, 'obj-flywheel-framework', J1, 'Answer the founder: approve M1 scope'),   // sent again (a restarted vexa-link)
].join('\n') + '\n'

function engine(on: any, session: string, extra: Record<string, string> = {}, spawn = true) {
  const prompts: string[] = []
  const spawned: any[] = []
  const writes: string[] = []
  const files: Record<string, string> = { [`${LINK}/jobs.jsonl`]: SPOOL, [`${LINK}/events.jsonl`]: '', ...extra }
  on('command.register', () => ({ value: { command: 'vexa' } }))
  on('tool.register', (_: unknown, e: any) => ({ value: { tool: `mcp__vexa-live__${e.name}` } }))
  on('ui.open', () => ({ value: { isPlaced: true } }))
  on('ui.toast', () => ({ value: undefined }))
  on('session.start', (_: unknown, e: any) => ({ cwd: e.cwd }))
  on('session.id', () => ({ value: session }))
  on('env.get', (_: unknown, e: any) => ({ value: e.name === 'HOME' ? HOME : undefined }))
  on('mcp.connect', () => ({ value: { isConnected: false } }))
  on('tool.list', () => ({ value: [] }))
  on('mcp.call', () => ({ value: { content: [{ type: 'text', text: '{}' }] } }))
  on('prompt.submit', (_: unknown, e: any) => { prompts.push(String(e.text)); return { text: e.text } })
  if (spawn) on('process.spawn', async function* (_: unknown, e: any) { spawned.push(e); return { value: { code: 0, signal: null } } })
  const dirOf = (p: string) => Object.keys(files).filter(f => f.startsWith(`${p}/`))
  on('fs.exists', (_: unknown, e: any) => ({ value: e.path in files || dirOf(e.path).length > 0 }))
  on('fs.read', (_: unknown, e: any) => (e.path in files ? { value: files[e.path] } : { deny: `ENOENT ${e.path}` }))
  on('fs.write', (_: unknown, e: any) => { files[e.path] = e.text; writes.push(e.path); return { value: undefined } })
  on('fs.list', (_: unknown, e: any) => {
    const names = new Map<string, 'file' | 'dir'>()
    for (const f of dirOf(e.path)) { const [head, ...tail] = f.slice(e.path.length + 1).split('/'); names.set(head!, tail.length ? 'dir' : 'file') }
    return { value: [...names].map(([name, kind]) => ({ name, kind, size: 0, mtimeMs: 0, isLink: false })) }
  })
  return { prompts, spawned, writes, files }
}
const lineFiles = (w: string[]) => w.filter(p => /\/\.vexa\/link\/(?:used\/|active\/|pinned$|owner$|offset$)/.test(p))

test('pure: the job lines for one chat, complete lines only; the wake names the job; the Brain is https', () => {
  const r = jobsIn(SPOOL + job(A, 'obj-flywheel-framework', J2, 'half'), 0, A)   // the last line is still being written
  expect(r.events.map(e => e.job)).toEqual([J1, J1])
  expect(r.next).toBe(SPOOL.length)
  expect(jobsIn(SPOOL, 0, B).events.map(e => [e.job, e.role])).toEqual([[J2, 'fw-desk']])
  expect(jobsIn(SPOOL, 0, '').events).toEqual([])
  expect(jobsIn(job(A, 'Bad Role', J1, 'x') + '\n' + job(A, 'ok', 'not-a-uuid', 'x') + '\n', 0, A).events).toEqual([])
  expect(jobsFileId(SPOOL)).toBe('f1')
  expect(jobsFileId(job(A, 'ok', J1, 'x') + '\n')).toBe('')
  const w = jobWake(jobsIn(SPOOL, 0, A).events[0]!)
  expect(w).toMatch(/^\[Vexa · job\] /)
  expect(w).toContain(`claim_agent_job with record "${J1}", rev 2`)
  expect(w).toContain('«obj-flywheel-framework»')
  expect(w.indexOf('session_page with role "obj-flywheel-framework"')).toBeGreaterThan(0)
  expect(w.indexOf('session_bind')).toBeGreaterThan(w.indexOf('session_page'))
  expect(w.indexOf('claim_agent_job')).toBeGreaterThan(w.indexOf('session_bind'))
  expect(brainUrl(undefined, undefined)).toBe(BRAIN_URL)
  expect(BRAIN_URL).toBe('https://brain.vexa.ai')
  expect(brainUrl('https://brain.example.com/', undefined)).toBe('https://brain.example.com')
  expect(brainUrl(undefined, 'https://staging-brain.example.com')).toBe('https://staging-brain.example.com')
  expect(brainUrl('http://brain.example.com', undefined)).toBe('')
  expect(brainUrl('https://x.com/path?q', undefined)).toBe('')
})

test('chat A (holds obj-flywheel-framework) wakes once for its job, never for B\'s; nothing of the line is touched', async ($, on) => {
  const clock = mock.clock(on)
  const t = engine(on, A)
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  for (let s = 0; s < 4; s++) await clock.advance(1_000)
  const jobs = t.prompts.filter(p => p.startsWith('[Vexa · job]'))
  expect(jobs).toHaveLength(1)
  expect(jobs[0]).toContain(J1)
  expect(jobs[0]).not.toContain(J2)
  expect(t.files[`${LINK}/jobs-said/${J1}-2`]).toBe(A)
  expect(lineFiles(t.writes)).toEqual([])
})

test('chat B (holds fw-desk) wakes only for its own job, from the same spool', async ($, on) => {
  const clock = mock.clock(on)
  const t = engine(on, B)
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  for (let s = 0; s < 4; s++) await clock.advance(1_000)
  const jobs = t.prompts.filter(p => p.startsWith('[Vexa · job]'))
  expect(jobs).toHaveLength(1)
  expect(jobs[0]).toContain(J2)
  expect(jobs[0]).not.toContain(J1)
  expect(lineFiles(t.writes)).toEqual([])
})

test('a third chat holding no role stays asleep; a job already said to this chat (a reload) is not said again', async ($, on) => {
  const clock = mock.clock(on)
  const t = engine(on, A, { [`${LINK}/jobs-said/${J1}-2`]: A })
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  for (let s = 0; s < 3; s++) await clock.advance(1_000)
  expect(t.prompts.filter(p => p.startsWith('[Vexa · job]'))).toEqual([])
})

test('the chat that owns the live-call line steps over another chat\'s job: no wake, no used/ for it, the owner stays', async ($, on) => {
  const clock = mock.clock(on)
  const OLD = SPOOL.split('\n').slice(1).join('\n')                     // job lines an older vexa-link left in the meeting spool
  const t = engine(on, 'c-owner', {
    [`${LINK}/events.jsonl`]: OLD,
    [`${LINK}/used/c-owner`]: '9', [`${LINK}/offset`]: '0', [`${LINK}/owner`]: 'c-owner',
    [`${LINK}/state.json`]: JSON.stringify({ state: 'running', ts: 0, pid: 1 }),
  })
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  for (let s = 0; s < 3; s++) { t.files[`${LINK}/state.json`] = JSON.stringify({ state: 'running', ts: s * 1_000, pid: 1 }); await clock.advance(1_000) }
  expect(t.prompts.filter(p => p.startsWith('[Vexa · job]'))).toEqual([])
  expect(t.writes.filter(p => p.includes('/used/'))).toEqual([])
  expect(t.files[`${LINK}/owner`]).toBe('c-owner')
  expect(Number(t.files[`${LINK}/offset`])).toBe(OLD.length)          // the line read past the old job lines
})

test('a job released back to waiting (a new rev) wakes its chat again; a rotated file is finished, then the new one read', async ($, on) => {
  const clock = mock.clock(on)
  const t = engine(on, A)
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  await clock.advance(1_000)
  // a line lands in f1 after the read, then the writer rotates: f1 → jobs.jsonl.old, f2 begins with a released J1 (rev 5)
  t.files[`${LINK}/jobs.jsonl.old`] = SPOOL + job(A, 'obj-flywheel-framework', J2, 'Late in f1', 1, 3) + '\n'
  t.files[`${LINK}/jobs.jsonl`] = head('f2') + '\n' + job(A, 'obj-flywheel-framework', J1, 'Answer the founder: approve M1 scope', 1, 5) + '\n'
  for (let s = 0; s < 3; s++) await clock.advance(1_000)
  const jobs = t.prompts.filter(p => p.startsWith('[Vexa · job]'))
  expect(jobs.map(p => p.match(/job ([0-9a-f-]{36}), rev (\d+)/)!.slice(1).join(' '))).toEqual([`${J1} 2`, `${J2} 3`, `${J1} 5`])
  expect(t.files[`${LINK}/jobs-said/${J1}-5`]).toBe(A)
  expect(lineFiles(t.writes)).toEqual([])
})

test('vexa_setup with no target answers for the Vexa product: {} starts its pairing, status says whether Vexa is connected', async ($, on) => {
  mock.clock(on)
  mock.store(on)
  const t = engine(on, A, {}, false)
  const spawned: any[] = []
  const fetched: string[] = []
  on('process.spawn', async function* (_: unknown, e: any) { spawned.push(e); return { value: { code: 0, signal: null } } })
  on('http.fetch', (_: unknown, e: any) => {
    fetched.push(String(e.url))
    if (String(e.url).endsWith('/pair')) return { value: { status: 201, ok: true, headers: {}, text: JSON.stringify({ code: 'VX-7K2M-Q9PD' }) } }
    return { value: { status: 200, ok: true, headers: {}, text: JSON.stringify({ bound: false }) } }
  })
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  const st = JSON.parse(String((await $.tool.call({ tool: 'mcp__vexa-live__vexa_setup', action: 'status' } as any)).result))
  expect(st).toEqual({ connected: false, email: null, tools: 0, code: null })
  const r = JSON.parse(String((await $.tool.call({ tool: 'mcp__vexa-live__vexa_setup' } as any)).result))
  expect(r.code).toBe('VX-7K2M-Q9PD')
  expect(r.signin_url).toMatch(/\/signin\?code=VX-7K2M-Q9PD$/)
  expect(fetched[0]).toBe('https://claude-rc.dev.vexa.ai/pair')
  expect(spawned.filter(s => String(s.argv[1]).endsWith('/bin/vexa-brain-login'))).toEqual([])
  void t
})

test('a desk with no Brain connected is told how to connect it; nothing is started', async ($, on) => {
  mock.clock(on)
  const t = engine(on, A)
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  const r = await $.tool.call({ tool: 'mcp__vexa-live__desk_role', role: 'fw-desk' } as any)
  expect(String(r.result)).toContain('call vexa_setup with target: "brain"')
  expect(String(r.result)).toContain('session_page with role "fw-desk"; if its session_id is not this chat\'s, session_bind it to this chat; if there is none, session_page_new.')
  expect(t.spawned).toEqual([])
})

test('vexa_setup with target "brain" signs in to the Brain (brain.vexa.ai by default), and a desk role then starts the job line', async ($, on) => {
  mock.clock(on)
  mock.store(on)
  const t = engine(on, A, {}, false)
  const spawned: any[] = []
  on('process.spawn', async function* (_: unknown, e: any) {
    spawned.push(e)
    if (String(e.argv[1]).endsWith('/bin/vexa-brain-login')) {
      yield { stream: 'stdout', text: 'open https://brain.vexa.ai/api/oauth/authorize?x=1\n' }
      t.files[`${HOME}/.vexa/brain/credentials.json`] = '{}'
      yield { stream: 'stdout', text: 'signed-in\n' }
    }
    return { value: { code: 0, signal: null } }
  })
  await $.session.start({ cwd: '/', surface: 'desktop', isInteractive: true })
  const r = JSON.parse(String((await $.tool.call({ tool: 'mcp__vexa-live__vexa_setup', target: 'brain' } as any)).result))
  expect(spawned[0].argv.slice(2)).toEqual(['https://brain.vexa.ai'])
  expect(r.sign_in_url).toBe('https://brain.vexa.ai/api/oauth/authorize?x=1')
  await new Promise(res => setTimeout(res, 10))
  expect(t.prompts.some(p => p.startsWith('[Vexa] The Brain (https://brain.vexa.ai) is connected'))).toBe(true)
  await $.tool.call({ tool: 'mcp__vexa-live__desk_role', role: 'obj-flywheel-framework' } as any)
  await new Promise(res => setTimeout(res, 10))
  const line = spawned.find(s => String(s.argv[1]).endsWith('/bin/vexa-link'))
  const st = JSON.parse(String((await $.tool.call({ tool: 'mcp__vexa-live__vexa_setup', target: 'brain', action: 'status' } as any)).result))
  expect(st.brain).toBe('https://brain.vexa.ai')
  expect(st.connected).toBe(true)
  expect(line?.argv.slice(2)).toEqual(['--jobs'])
  expect(line?.env).toBeUndefined()
})
