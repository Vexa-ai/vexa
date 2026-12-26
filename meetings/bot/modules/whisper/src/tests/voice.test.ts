/**
 * A voice is told from noise by its pitch, whatever its level: speech-like audio is found at a level
 * where noise with pauses, keys, breath, a fan, hum, beeps and knocks are not.
 *   npx tsx src/tests/voice.test.ts
 */
import { voicedSeconds } from '../index.js';

let failed = 0;
const check = (name: string, cond: boolean, detail = '') => { console.log(`  ${cond ? '✅' : '❌'} ${name}${cond ? '' : '  — ' + detail}`); if (!cond) failed++; };
const SR = 16000, SEC = 24, MIN = 0.0025;
let seed = 7;
const rnd = () => { seed = (seed * 1103515245 + 12345) % 2147483648; return seed / 2147483648; };
const white = () => rnd() * 2 - 1;
/** Noise between two frequencies: the difference of two one-pole low-passes. */
const band = (lo: number, hi: number) => {
  const a = 1 - Math.exp((-2 * Math.PI * hi) / SR), b = 1 - Math.exp((-2 * Math.PI * lo) / SR);
  let x = 0, y = 0;
  return () => { x += a * (white() - x); y += b * (x - y); return x - y; };
};
const make = (f: (i: number) => number, level: number): Float32Array => {
  const x = new Float32Array(SEC * SR);
  for (let i = 0; i < x.length; i++) x[i] = f(i);
  const steps: number[] = [];
  for (let i = 0; i + 512 <= x.length; i += 512) { let s = 0; for (let k = i; k < i + 512; k++) s += x[k] * x[k]; steps.push(s / 512); }
  steps.sort((p, q) => q - p);
  const loud = steps.slice(0, Math.ceil(steps.length * 0.3));
  const gain = level / Math.sqrt(loud.reduce((s, v) => s + v, 0) / loud.length);
  return x.map((v) => v * gain);
};
/** Syllables four a second on a pitch that glides, with hiss between them. */
const voice = (pitch: number) => {
  let phase = 0;
  return (i: number) => {
    const t = i / SR;
    phase += (2 * Math.PI * pitch * (1 + 0.15 * Math.sin(2 * Math.PI * 0.7 * t))) / SR;
    const syllable = Math.max(0, Math.sin(2 * Math.PI * 4 * t));
    return syllable * (Math.sin(phase) + 0.7 * Math.sin(2 * phase) + 0.5 * Math.sin(3 * phase)) + 0.05 * white();
  };
};
/** One tone that glides from one pitch to another in 2.05 s, over and over. */
const tone = (from: number, to: number) => (i: number) => {
  const t = (i % 32800) / SR;
  return Math.sin(2 * Math.PI * (from * t + ((to - from) * t * t) / 4.1));
};
const hum = (hz: number) => (i: number) => Math.sin((2 * Math.PI * hz * i) / SR) + 0.5 * Math.sin((4 * Math.PI * hz * i) / SR);
/** The share of 2 s windows that hold at least a quarter second of voice. */
const share = (x: Float32Array): number => {
  let found = 0, all = 0;
  for (let i = 0; i + 2 * SR <= x.length; i += 2 * SR) { all++; if (voicedSeconds(x.subarray(i, i + 2 * SR), SR, MIN) >= 0.25) found++; }
  return found / all;
};

for (const pitch of [90, 140, 220]) for (const level of [0.004, 0.05]) {
  const s = share(make(voice(pitch), level));
  check(`a voice at ${pitch} Hz, RMS ${level}, is found`, s === 1, `${s}`);
}
check('a voice quieter than the asked level is not', voicedSeconds(make(voice(140), 0.001), SR, MIN) === 0);
check('silence holds none', voicedSeconds(new Float32Array(SR), SR, MIN) === 0);
check('audio shorter than one step holds none', voicedSeconds(new Float32Array(200).fill(0.1), SR, MIN) === 0);

const breath = band(300, 2500), fan = band(60, 400), rumble = band(20, 180), rustle = band(1000, 6000);
let key = 0, next = 0, ring = 1500, knock = 0, again = 0;
const sounds: Record<string, (i: number) => number> = {
  'noise 64 ms in every 256 ms': (i) => white() * (i % 4096 < 1024 ? 1 : 1 / 6),
  'noise 96 ms in every 256 ms, silence between': (i) => (i % 4096 < 1536 ? white() : 0),
  'steady noise': () => white(),
  keyboard: (i) => { if (i >= next) { key = 0.5 + rnd(); ring = 900 + 2500 * rnd(); next = i + SR * (0.06 + 0.22 * rnd()); } key *= Math.exp(-1 / (0.012 * SR)); return key * (white() + Math.sin((2 * Math.PI * ring * i) / SR)); },
  breathing: (i) => { const t = (i / SR) % 3.6; return breath() * (t < 1.2 ? Math.sin((Math.PI * t) / 1.2) : t > 1.6 && t < 3.2 ? Math.sin((Math.PI * (t - 1.6)) / 1.6) : 0); },
  fan: () => fan(),
  traffic: (i) => rumble() * (0.6 + 0.4 * Math.sin(i / SR)),
  rustling: (i) => rustle() * (((Math.floor(i / 2400) * 7919) % 11) / 11),
  'hum 50 Hz': hum(50), 'hum 120 Hz': hum(120),
  'hum 100 Hz in bursts': (i) => (i % SR < SR / 2 ? hum(100)(i) : 0),
  beeps: (i) => (i % SR < 6400 ? Math.sin((2 * Math.PI * 350 * i) / SR) : 0),
  'a gliding tone, 100 Hz and up': (i) => Math.sin((2 * Math.PI * (100 + (15 * i) / SR) * i) / SR),
  'a tone from 100 to 131 Hz': tone(100, 131),
  'a tone from 200 to 330 Hz': tone(200, 330),
  'a tone falling from 300 to 120 Hz': tone(300, 120),
  'a tone gliding up and down': (i) => Math.sin(2 * Math.PI * ((230 * i) / SR - 119 * Math.cos((0.4 * Math.PI * i) / SR))),
  'a whistle, 300 to 3000 Hz': (i) => Math.sin(2 * Math.PI * ((1650 * i) / SR - 1934 * Math.cos((2 * Math.PI * i) / SR / 9))),
  'a siren with weak overtones': (i) => [1, 0.5, 0.33].reduce((s, a, k) => s + a * Math.sin(2 * Math.PI * (k + 1) * ((230 * i) / SR - 47.7 * Math.cos((2 * Math.PI * i) / SR / 3))), 0),
  'two tones in turn': (i) => (i % SR < 6400 ? Math.sin((2 * Math.PI * (i % (2 * SR) < SR ? 440 : 350) * i) / SR) : 0),
  knocks: (i) => { if (i >= again) { knock = 1; again = i + SR * (0.3 + 0.7 * rnd()); } knock *= Math.exp(-1 / (0.05 * SR)); return knock * (Math.sin((2 * Math.PI * 95 * i) / SR) + 0.6 * white()); },
};
for (const [name, sound] of Object.entries(sounds)) {
  const s = share(make(sound, 0.006));
  check(`${name}: no voice found`, s === 0, `${s}`);
}
if (failed) { console.error(`\n❌ voice: ${failed} checks FAILED.`); process.exit(1); }
console.log('\n✅ voice: found by its pitch at any level; noise is not');
