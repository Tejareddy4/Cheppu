import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';
import test from 'node:test';

const source = readFileSync(new URL('../src/voice.jsx', import.meta.url), 'utf8')
  .split('export function SpeakButton')[0].replace(/^import .*;\r?\n/gm, '').replaceAll('export ', '');
const tick = () => new Promise((resolve) => setImmediate(resolve));

function harness(fetch, play) {
  const spoken = [], notices = [];
  let now = 100;
  const ctx = vm.createContext({
    fetch, AbortController, AbortSignal, Date: { now: () => now },
    setTimeout: () => 1, clearTimeout() {},
    window: { speechSynthesis: { cancel() {}, getVoices: () => [], speak: (u) => { spoken.push(u); queueMicrotask(() => u.onend()); } } },
    Audio: class { pause() {} play() { if (this.src.startsWith('data:audio/wav;base64,') && !this.src.includes('UklGRiQ')) { if (play) play(this); else queueMicrotask(() => this.onended()); } return Promise.resolve(); } },
    SpeechSynthesisUtterance: class { constructor(text) { this.text = text; } },
    bcp: (lang) => lang, translate: (_lang, en) => en, toast: { push: (message) => notices.push(message) },
  });
  vm.runInContext(source, ctx);
  return { ctx, spoken, notices, advance: () => { now += 31000; } };
}

test('long unpunctuated speech is bounded without losing text', () => {
  const { ctx } = harness();
  const text = 'word '.repeat(700) + 'x'.repeat(1000);
  const chunks = vm.runInContext(`parts(${JSON.stringify(text)})`, ctx);
  assert.ok(chunks.every((part) => part.length <= 600));
  assert.equal(chunks.join('').replaceAll(' ', ''), text.replaceAll(' ', ''));
});

test('server failure falls back to readable browser speech at the chosen rate', async () => {
  const { ctx, spoken } = harness(async (url) => ({ ok: true, json: async () => url.endsWith('health') ? { speech: true } : { audio: null } }));
  await ctx.speak('Hello citizen.', 'te-IN', 0.8);
  assert.equal(spoken[0].text, 'Hello citizen.');
  assert.equal(spoken[0].rate, 0.8);
  assert.equal(spoken[0].lang, 'te-IN');
});

test('availability refreshes after an outage and is separate for speaking and listening', async () => {
  let healthCalls = 0, speechCalls = 0;
  const h = harness(async (url) => {
    if (url.endsWith('health')) { healthCalls++; return { ok: true, json: async () => ({ speech_speak: healthCalls > 1, speech_listen: false }) }; }
    speechCalls++; return { ok: true, json: async () => ({ audio: 'audio' }) };
  });
  await h.ctx.speak('First', 'en-IN');
  h.advance();
  await h.ctx.speak('Second', 'en-IN');
  assert.equal(healthCalls, 2);
  assert.equal(speechCalls, 1);
  assert.equal(h.spoken.length, 1);
});

test('the next chunk is fetched while the first plays; stop cancels pending work', async () => {
  const fetches = [], players = [];
  const { ctx } = harness(async (url, options) => {
    if (url.endsWith('health')) return { ok: true, json: async () => ({ speech: true }) };
    fetches.push(options);
    return { ok: true, json: async () => ({ audio: 'audio' }) };
  }, (player) => players.push(player));
  const speaking = ctx.speak('a'.repeat(1200), 'en-IN');
  await tick();
  assert.equal(fetches.length, 2);
  assert.equal(players.length, 1);
  ctx.hush();
  await speaking;
  assert.ok(fetches.every((call) => call.signal.aborted));
  assert.equal(players.length, 1);
});

test('failed audio playback uses browser speech instead of silently dropping the reply', async () => {
  const { ctx, spoken } = harness(async (url) => ({ ok: true, json: async () => url.endsWith('health') ? { speech: true } : { audio: 'bad-audio' } }),
    (player) => queueMicrotask(() => player.onerror()));
  await ctx.speak('You can still hear this.', 'en-IN');
  assert.equal(spoken[0].text, 'You can still hear this.');
});
