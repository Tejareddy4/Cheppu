import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import vm from 'node:vm';

const source = readFileSync(new URL('../src/hooks/useRecorder.js', import.meta.url), 'utf8')
  .replace(/^import .*;\r?\n/gm, '').replaceAll('export ', '');

function setup() {
  const requests = [], processors = [];
  let contexts = 0;
  const context = vm.createContext({
    useRef: (current) => ({ current }), useCallback: (fn) => fn, Blob,
    navigator: { mediaDevices: { getUserMedia: () => new Promise((resolve, reject) => requests.push({ resolve, reject })) } },
    window: { AudioContext: class {
      constructor() { contexts++; this.sampleRate = 16000; }
      resume() { return Promise.resolve(); }
      createMediaStreamSource() { return { connect() {}, disconnect() {} }; }
      createScriptProcessor() { const processor = { connect() {}, disconnect() {} }; processors.push(processor); return processor; }
    } },
  });
  vm.runInContext(source, context);
  return { recorder: context.useRecorder(), requests, processors, contexts: () => contexts };
}

function stream() {
  let stops = 0;
  return { getTracks: () => [{ stop: () => stops++ }], stops: () => stops };
}

for (const action of ['stop', 'cancel']) {
  test(`${action} during permission request releases a late microphone without recording`, async () => {
    const h = setup(), mic = stream();
    const result = h.recorder.record();
    h.recorder[action]();
    h.requests[0].resolve(mic);
    assert.equal((await result).cancelled, true);
    assert.equal(mic.stops(), 1);
    assert.equal(h.contexts(), 0);
  });
}

test('a superseded permission request cannot cancel the newer recording', async () => {
  const h = setup(), oldMic = stream(), newMic = stream();
  const old = h.recorder.record(), current = h.recorder.record();
  h.requests[1].resolve(newMic);
  await new Promise((resolve) => setImmediate(resolve));
  h.requests[0].resolve(oldMic);
  assert.equal((await old).cancelled, true);
  assert.equal(oldMic.stops(), 1);
  assert.equal(newMic.stops(), 0);
  h.recorder.cancel();
  assert.equal((await current).cancelled, true);
  assert.equal(newMic.stops(), 1);
});

test('permission rejection after cancellation is discarded, while active rejection is reported', async () => {
  const h = setup();
  const cancelled = h.recorder.record();
  h.recorder.cancel();
  h.requests[0].reject(new Error('denied'));
  assert.equal((await cancelled).cancelled, true);
  const current = h.recorder.record();
  h.requests[1].reject(new Error('denied'));
  await assert.rejects(current, /denied/);
});

test('manual stop still returns recorded audio and releases the microphone', async () => {
  const h = setup(), mic = stream();
  const result = h.recorder.record();
  h.requests[0].resolve(mic);
  await new Promise((resolve) => setImmediate(resolve));
  h.processors[0].onaudioprocess({ inputBuffer: { getChannelData: () => new Float32Array(6400).fill(0.3) } });
  h.recorder.stop();
  const audio = (await result).blob;
  assert.equal(audio.type, 'audio/wav');
  assert.ok(audio.size > 44);
  assert.equal(mic.stops(), 1);
});
