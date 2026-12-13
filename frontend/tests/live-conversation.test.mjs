import assert from 'node:assert/strict';
import test from 'node:test';
import { createLiveConversation } from '../src/liveConversation.js';
import { liveCopy } from '../src/liveCopy.js';

const tick = () => new Promise((resolve) => setTimeout(resolve, 5));
const deferred = () => { let resolve; const promise = new Promise((r) => { resolve = r; }); return { promise, resolve }; };
function harness(options) {
  const listens = [], answers = [], speeches = [], states = [];
  const io = { listen() { const d = deferred(); listens.push(d); return d.promise; },
    answer(text, signal) { const d = deferred(); answers.push({ ...d, text, signal }); return d.promise; },
    speak(reply) { const d = deferred(); speeches.push({ ...d, reply }); return d.promise; },
    cancelListen() {}, cancelAnswer() {}, hush() {}, onIdle() { states.push('paused'); } };
  const loop = createLiveConversation(() => io, (stage) => states.push(stage), options);
  return { loop, listens, answers, speeches, states, io };
}
test('two spoken questions continue automatically and listening waits for playback', async () => {
  const h = harness(); h.loop.start();
  try {
    h.listens[0].resolve('First question'); await tick();
    assert.equal(h.answers[0].text, 'First question');
    h.answers[0].resolve({ answer: 'First answer', lang: 'te-IN' }); await tick();
    assert.equal(h.listens.length, 1);
    h.speeches[0].resolve(); await tick();
    assert.equal(h.listens.length, 2);
    h.listens[1].resolve('Follow-up'); await tick();
    h.answers[1].resolve({ answer: 'Second answer' }); await tick();
    assert.equal(h.speeches.length, 2);
    h.speeches[1].resolve(); await tick();
    assert.equal(h.listens.length, 3);
  } finally { h.loop.stop(); }
});
test('stopping during recognition discards late words', async () => {
  const h = harness(); const run = h.loop.start(); h.loop.stop();
  h.listens[0].resolve('Late question'); await run;
  assert.equal(h.answers.length, 0); assert.equal(h.states.at(-1), 'idle');
});
test('interrupting an answer aborts it and a stale reply cannot speak', async () => {
  const h = harness(); h.loop.start(); h.listens[0].resolve('First'); await tick();
  h.loop.start(); assert.equal(h.answers[0].signal.aborted, true);
  h.answers[0].resolve({ answer: 'Stale answer' }); await tick();
  assert.equal(h.speeches.length, 0); assert.equal(h.listens.length, 2); h.loop.stop();
});
test('stop during playback cannot reopen the microphone', async () => {
  const h = harness(); h.loop.start(); h.listens[0].resolve('Question'); await tick();
  h.answers[0].resolve({ answer: 'Answer' }); await tick(); h.loop.stop();
  h.speeches[0].resolve(); await tick(); assert.equal(h.listens.length, 1);
});
test('recognition and API failures stop the loop, rather than retrying charges', async () => {
  const h = harness(); const run = h.loop.start(); h.listens[0].resolve(null); await run;
  assert.equal(h.states.at(-1), 'idle'); assert.equal(h.answers.length, 0);
  h.loop.start(); h.listens[1].resolve('Question'); await tick(); h.answers[0].resolve(null); await tick();
  assert.equal(h.states.at(-1), 'idle'); assert.equal(h.speeches.length, 0);
});
test('silent and overlong sessions stop with a resumable notice', async () => {
  const h = harness({ idleMs: 0 }); const run = h.loop.start(); h.listens[0].resolve(''); await run;
  assert.equal(h.states.at(-1), 'paused');
  const limited = harness({ sessionMs: 5 }); limited.loop.start(); await tick();
  assert.equal(limited.states.at(-1), 'paused'); limited.listens[0].resolve('Late');
});
test('live controls are localized in all eleven languages', () => {
  for (const lang of ['en','te','hi','ta','kn','ml','mr','gu','bn','od','pa']) {
    const copy = liveCopy(`${lang}-IN`);
    assert.ok(Object.values(copy).every(Boolean));
    if (lang !== 'en') assert.notEqual(copy.start, liveCopy('en-IN').start);
  }
});
