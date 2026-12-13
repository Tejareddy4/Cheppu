import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';
import test from 'node:test';

const source = readFileSync(new URL('../src/hooks/useVoiceSession.js', import.meta.url), 'utf8')
  .replace(/^import .*;\r?\n/gm, '').replace('export function', 'function');
const tick = () => new Promise((resolve) => setImmediate(resolve));

function languageHarness(sendText, getLive = async () => ({ enabled: false })) {
  const data = [], languages = [], banners = [];
  let callbacks;
  const storage = { getItem: () => null, setItem() {}, removeItem() {} };
  const response = (lang = 'en-IN') => ({ session_id: 'one', lang, reply: '', step: 'COLLECT', mock: true, choices: [{ label: lang, value: 'same-value' }] });
  const context = vm.createContext({
    useState: (value) => [value, (next) => { if (next?.session_id) data.push(next); if (typeof next === 'string' && next.endsWith('-IN')) languages.push(next); if (typeof value === 'boolean') banners.push(next); }],
    useRef: (current) => ({ current }), useEffect() {}, useRecorder: () => ({ level: {}, cancel() {} }),
    useLiveVoice: (options) => { callbacks = options; return { start: async () => true, close() {}, resume() {}, say() {} }; },
    window: { location: { search: '' } }, localStorage: storage, sessionStorage: storage, URLSearchParams,
    DEFAULT_LANG: 'en-IN', STATUS: {}, bcp: (x) => x, iso2: (x) => x, setTimeout: () => 1, clearTimeout() {},
    api: { createSession: async () => response(), getLive, sendText },
  });
  vm.runInContext(source, context);
  return { session: context.useVoiceSession(), data, languages, banners, response, callbacks: () => callbacks };
}

test('a failed language switch keeps the previous language and choices; Retry changes them together', async () => {
  let fail = true, resolveSwitch;
  const h = languageHarness(async (_id, _text, event, lang) => {
    assert.equal(event, 'lang');
    await new Promise((resolve) => { resolveSwitch = resolve; });
    if (fail) throw new Error('offline');
    return h.response(lang);
  });
  h.session.startSession('en-IN'); await tick();
  h.session.switchLang('ta-IN'); await tick();
  assert.equal(h.languages.at(-1), 'en-IN');
  assert.equal(h.data.at(-1).choices[0].label, 'en-IN');
  resolveSwitch(); await tick();
  assert.equal(h.languages.at(-1), 'en-IN');
  assert.equal(h.data.at(-1).lang, 'en-IN');
  fail = false;
  h.session.retry(); await tick(); resolveSwitch(); await tick();
  assert.equal(h.languages.at(-1), 'ta-IN');
  assert.equal(h.data.at(-1).choices[0].label, 'ta-IN');
});

test('language switches wait for a Live write and discard its old-language screen', async () => {
  let resolveWrite;
  const calls = [];
  const h = languageHarness(async (_id, _text, event, lang) => {
    calls.push(event);
    if (event === 'text') await new Promise((resolve) => { resolveWrite = resolve; });
    return { ...h.response(lang || 'en-IN'), fields: [{ key: 'applicant_name', value: 'Lakshmi' }] };
  }, async () => ({ enabled: true }));
  h.session.startSession('en-IN'); await tick();
  const turn = h.callbacks().onTool({ name: 'cheppu_turn', args: { utterance: 'Lakshmi' } }, () => {}, () => true);
  await tick();
  h.session.switchLang('hi-IN'); await tick();
  assert.deepEqual(calls, ['text']);
  resolveWrite(); await turn; await tick();
  assert.deepEqual(calls, ['text', 'lang']);
  assert.equal(h.data.length, 2);
  assert.equal(h.data.at(-1).lang, 'hi-IN');
  assert.equal(h.data.at(-1).fields[0].value, 'Lakshmi');
});

for (const latest of ['ta-IN', 'en-IN']) test(`rapid language changes apply only the latest selection (${latest})`, async () => {
  const calls = []; let resolveFirst;
  const h = languageHarness(async (_id, _text, _event, lang) => {
    calls.push(lang);
    if (calls.length === 1) await new Promise((resolve) => { resolveFirst = resolve; });
    return h.response(lang);
  });
  h.session.startSession('en-IN'); await tick();
  h.session.switchLang('hi-IN'); await tick();
  h.session.switchLang(latest); await tick();
  assert.deepEqual(calls, ['hi-IN']);
  resolveFirst(); await tick();
  assert.deepEqual(calls, ['hi-IN', latest]);
  assert.equal(h.data.some((data) => data.lang === 'hi-IN'), false);
  assert.equal(h.languages.at(-1), latest);
});

test('Live form writes serialize and a canceled result cannot replace the current screen', async () => {
  let callbacks, resolveFirst;
  const requests = [], replies = [], data = [], asks = [];
  let savedName = '';
  const response = (reply) => ({ session_id: 'one', lang: 'en-IN', reply, step: 'COLLECT', mock: true, fields: [{ key: 'applicant_name', value: savedName }] });
  const storage = { getItem: () => null, setItem() {}, removeItem() {} };
  const live = { start: async () => true, close() {}, resume() {}, say() {}, interrupt() {} };
  const context = vm.createContext({
    useState: (value) => [value, (next) => { if (next?.session_id) data.push(next); }],
    useRef: (current) => ({ current }), useEffect() {},
    useRecorder: () => ({ level: {}, cancel() {} }), useLiveVoice: (options) => { callbacks = options; return live; },
    window: { location: { search: '' } }, localStorage: storage, sessionStorage: storage, URLSearchParams,
    DEFAULT_LANG: 'en-IN', STATUS: {}, bcp: (x) => x, iso2: (x) => x, setTimeout: () => 1, clearTimeout() {},
    api: { createSession: async () => response('What is your name?'), getLive: async () => ({ enabled: true }),
      sendText: async (_sid, text) => { requests.push(text); if (requests.length === 1) await new Promise((resolve) => { resolveFirst = resolve; }); savedName = text; return response(text); },
      ask: async () => { asks.push(savedName); return { say: 'The office will confirm. What is your village?' }; } },
  });
  vm.runInContext(source, context);
  const session = context.useVoiceSession();
  session.startSession('en-IN');
  await tick();
  let firstCurrent = true;
  const first = callbacks.onTool({ name: 'cheppu_turn', args: { utterance: 'Lakshmi' } }, (r) => replies.push(r), () => firstCurrent);
  await tick();
  firstCurrent = false;
  const question = callbacks.onTool({ name: 'cheppu_ask', args: { question: 'Which office?' } }, (r) => replies.push(r), () => true);
  const second = callbacks.onTool({ name: 'cheppu_turn', args: { utterance: 'Rama' } }, (r) => replies.push(r), () => true);
  await tick();
  assert.deepEqual(requests, ['Lakshmi']);
  assert.deepEqual(asks, []);
  resolveFirst();
  await Promise.all([first, question, second]);
  assert.deepEqual(requests, ['Lakshmi', 'Rama']);
  assert.deepEqual(asks, ['Lakshmi']);
  assert.deepEqual(replies.map((r) => r.say), ['The office will confirm. What is your village?', 'Rama']);
  assert.equal(data.at(-1).reply, 'Rama');
  assert.equal(data.some((r) => r.reply === 'Lakshmi'), false);
  assert.equal(data.find((r) => r.reply.startsWith('The office')).fields[0].value, 'Lakshmi');
});

test('a late Live token cannot open a second voice after startup fallback', async () => {
  let resolveToken, startCount = 0, fallbackTimer;
  const storage = { getItem: () => null, setItem() {}, removeItem() {} };
  const context = vm.createContext({
    useState: (value) => [value, () => {}], useRef: (current) => ({ current }), useEffect() {},
    useRecorder: () => ({ level: {}, cancel() {} }),
    useLiveVoice: () => ({ start: async () => { startCount++; return true; }, close() {} }),
    window: { location: { search: '' } }, localStorage: storage, sessionStorage: storage, URLSearchParams,
    DEFAULT_LANG: 'en-IN', STATUS: {}, bcp: (x) => x, iso2: (x) => x,
    setTimeout: (fn, ms) => { if (ms === 12000) fallbackTimer = fn; return 1; }, clearTimeout() {},
    api: { createSession: async () => ({ session_id: 'one', lang: 'en-IN', reply: 'Hello', mock: true }),
      getLive: () => new Promise((resolve) => { resolveToken = resolve; }) },
  });
  vm.runInContext(source, context);
  const session = context.useVoiceSession();
  session.startSession('en-IN');
  await tick();
  await fallbackTimer();
  resolveToken({ enabled: true });
  await tick();
  assert.equal(startCount, 0);
});
