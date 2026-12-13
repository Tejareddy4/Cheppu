import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import vm from 'node:vm';

const voice = readFileSync(new URL('../src/voice.jsx', import.meta.url), 'utf8');
const source = voice.slice(voice.indexOf('const digits'), voice.indexOf('export function MicButton')).replaceAll('export ', '');
const tick = () => new Promise((resolve) => setImmediate(resolve));

function setup(health) {
  const errors = [], states = [], cleanups = [], effects = [], uploads = [];
  let recordings = 0;
  const context = vm.createContext({
    useRef: (current) => ({ current }), useState: (value) => [value, (value) => states.push(value)],
    useEffect: (effect, deps) => { effects.push({ effect, deps }); cleanups.push(effect()); }, hush() {}, serverSpeech: health,
    browserListenUntil: 0, Date, AbortController, FormData, setTimeout, clearTimeout,
    bcp: (lang) => lang, translate: (_lang, en) => en, toast: { push: (message) => errors.push(message) },
    useRecorder: () => ({ record: async () => { recordings++; return { blob: new Blob(['audio']) }; }, cancel() {}, stop() {} }),
    fetch: async (_url, options) => { uploads.push(options); return { ok: false }; },
    SR: class {
      start() { this.onresult({ results: [[{ transcript: 'browser answer' }]] }); this.onend(); }
      stop() {} abort() {}
    },
  });
  vm.runInContext(source, context);
  return { mic: context.useMic('en-IN'), errors, states, uploads, cleanups, effects, recordings: () => recordings };
}

test('stopping during a slow health check prevents a late microphone start', async () => {
  let resolveHealth;
  const h = setup(() => new Promise((resolve) => { resolveHealth = resolve; }));
  const result = h.mic.listen();
  h.mic.stop();
  resolveHealth(true);
  assert.equal(await result, null);
  assert.equal(h.recordings(), 0);
  assert.equal(h.states.at(-1), 'idle');
});

test('unmount during a health check prevents recording and late state updates', async () => {
  let resolveHealth;
  const h = setup(() => new Promise((resolve) => { resolveHealth = resolve; }));
  const result = h.mic.listen();
  h.cleanups.forEach((cleanup) => cleanup());
  const updates = h.states.length;
  resolveHealth(true);
  assert.equal(await result, null);
  assert.equal(h.recordings(), 0);
  assert.equal(h.states.length, updates);
});

test('language change cancels a pending listen even after the new effect becomes active', async () => {
  let resolveHealth;
  const h = setup(() => new Promise((resolve) => { resolveHealth = resolve; }));
  assert.equal(h.effects[0].deps[0], 'en-IN');
  const result = h.mic.listen();
  h.cleanups[0]();
  h.effects[0].effect();
  resolveHealth(true);
  assert.equal(await result, null);
  assert.equal(h.recordings(), 0);
  assert.equal(h.states.at(-1), 'idle');
});

test('a failed transcription offers recovery and the next tap uses browser recognition', async () => {
  const h = setup(async () => true);
  assert.equal(await h.mic.listen(), null);
  assert.match(h.errors[0], /try browser speech/);
  assert.equal(await h.mic.listen(), 'browser answer');
  assert.equal(h.recordings(), 1);
  assert.equal(h.uploads.length, 1);
});

test('a stopped health check cannot reset a newer attempt to idle', async () => {
  const pending = [];
  const h = setup(() => new Promise((resolve) => pending.push(resolve)));
  const first = h.mic.listen();
  h.mic.stop();
  const second = h.mic.listen();
  pending[0](true);
  await first;
  assert.equal(h.states.at(-1), 'listening');
  pending[1](false);
  assert.equal(await second, 'browser answer');
  await tick();
  assert.equal(h.states.at(-1), 'idle');
});
