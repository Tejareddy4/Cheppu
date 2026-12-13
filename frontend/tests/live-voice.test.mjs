import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';
import test from 'node:test';

const source = readFileSync(new URL('../src/hooks/useGeminiVoice.js', import.meta.url), 'utf8')
  .replace(/^import .*;\r?\n/gm, '').replace('export function', 'function');

function voice(getUserMedia = async () => ({ getTracks: () => [{ stop() {} }] })) {
  const sockets = [], nodes = [], playing = [], statuses = [], tools = [];
  let fallbacks = 0, interrupted = 0;
  const node = () => ({ connect() {}, disconnect() {}, gain: { value: 0 } });
  class AudioContext {
    currentTime = 1;
    destination = {};
    audioWorklet = { addModule: async () => {} };
    resume() { return Promise.resolve(); }
    close() { return Promise.resolve(); }
    createMediaStreamSource() { return node(); }
    createGain() { return node(); }
    createAnalyser() { return { ...node(), getFloatTimeDomainData() {}, fftSize: 512 }; }
    createBuffer(channels, length, rate) { return { duration: length / rate, getChannelData: () => new Float32Array(length) }; }
    createBufferSource() {
      const result = { ...node(), start() { playing.push(result); }, stop() { result.stopped = true; } };
      return result;
    }
  }
  class WebSocket {
    static OPEN = 1;
    readyState = 1;
    sent = [];
    constructor() { sockets.push(this); }
    send(data) { this.sent.push(JSON.parse(data)); }
    close() { this.readyState = 3; this.onclose?.(); }
    receive(data) { this.onmessage({ data: JSON.stringify(data) }); }
  }
  const context = vm.createContext({
    useRef: (current) => ({ current }), useCallback: (fn) => fn,
    navigator: { mediaDevices: { getUserMedia } },
    AudioContext, WebSocket, AudioWorkletNode: class { constructor() { this.port = {}; nodes.push(this); } connect() {} disconnect() {} },
    officer: { interrupt() { interrupted++; }, endTurn() {}, sendPcm: () => false },
    setTimeout: () => 1, clearTimeout() {}, requestAnimationFrame() {}, performance: { now: () => 1 },
    Uint8Array, Int16Array, Float32Array, ArrayBuffer, TextDecoder,
    btoa: (s) => Buffer.from(s, 'binary').toString('base64'), atob: (s) => Buffer.from(s, 'base64').toString('binary'),
  });
  vm.runInContext(source, context);
  const hook = context.useGeminiVoice({ speech: { current: {} }, onStatus: (x) => statuses.push(x), onLevel() {},
    onTool: (call, respond, current) => tools.push({ call, respond, current }), onFallback: () => fallbacks++ });
  return { hook, sockets, nodes, playing, statuses, tools, get fallbacks() { return fallbacks; }, get interrupted() { return interrupted; } };
}

async function connected() {
  const v = voice();
  await v.hook.start({ ws_url: 'wss://example.invalid', token: 'fake', setup: {} }, 'Hello', 'session');
  v.sockets[0].onopen();
  v.sockets[0].receive({ setupComplete: {} });
  return v;
}

test('speech remains interruptible, verification hold mutes, and interruption clears queued audio', async () => {
  const v = await connected(), ws = v.sockets[0], mic = v.nodes[0];
  ws.receive({ serverContent: { modelTurn: { parts: [{ inlineData: { data: Buffer.from(new Int16Array([300, 400]).buffer).toString('base64') } }] } } });
  const pcm = new Int16Array([5000, 5000]).buffer;
  mic.port.onmessage({ data: pcm });
  assert.equal(ws.sent.at(-1).realtimeInput.audio.data, Buffer.from(pcm).toString('base64'));
  ws.receive({ serverContent: { interrupted: true } });
  assert.ok(v.playing.every((x) => x.stopped));
  assert.ok(v.interrupted > 0);
  v.hook.hold();
  mic.port.onmessage({ data: pcm });
  assert.equal(ws.sent.at(-1).realtimeInput.audio.data, Buffer.alloc(4).toString('base64'));
  v.hook.resume();
  mic.port.onmessage({ data: pcm });
  assert.equal(ws.sent.at(-1).realtimeInput.audio.data, Buffer.from(pcm).toString('base64'));
});

test('cancelled RAG result never speaks over the next turn', async () => {
  const v = await connected(), ws = v.sockets[0];
  v.nodes[0].port.onmessage({ data: new Int16Array([5000]).buffer });
  ws.receive({ toolCall: { functionCalls: [{ id: 'rag-1', name: 'cheppu_ask', args: { question: 'Which documents?' } }] } });
  assert.equal(v.tools.length, 1);
  ws.receive({ toolCallCancellation: { ids: ['rag-1'] } });
  assert.equal(v.tools[0].current(), false);
  const count = ws.sent.length;
  v.tools[0].respond({ say: 'A late answer' });
  assert.equal(ws.sent.length, count);
});

test('manual skip suppresses the rest of the old streamed reply', async () => {
  const v = await connected(), ws = v.sockets[0];
  const audio = { serverContent: { modelTurn: { parts: [{ inlineData: { data: Buffer.from(new Int16Array([300]).buffer).toString('base64') } }] } } };
  ws.receive(audio);
  assert.equal(v.playing.length, 1);
  v.hook.interrupt();
  ws.receive(audio);
  assert.equal(v.playing.length, 1);
  assert.equal(v.statuses.at(-1), 'listening');
  ws.receive({ serverContent: { turnComplete: true } });
  ws.receive(audio);
  assert.equal(v.playing.length, 2);
});

test('a typed reply after an idle interrupt speaks immediately', async () => {
  const v = await connected(), ws = v.sockets[0];
  ws.receive({ serverContent: { turnComplete: true } });
  v.hook.interrupt();
  assert.equal(v.hook.say('Please tell me your village.'), true);
  assert.ok(ws.sent.at(-1).realtimeInput.text.endsWith('Please tell me your village.'));
  ws.receive({ serverContent: { modelTurn: { parts: [{ inlineData: { data: Buffer.from(new Int16Array([300]).buffer).toString('base64') } }] } } });
  assert.equal(v.playing.length, 1);
});

test('a typed reply waits for skipped old audio to finish, then becomes audible', async () => {
  const v = await connected(), ws = v.sockets[0];
  const audio = { serverContent: { modelTurn: { parts: [{ inlineData: { data: Buffer.from(new Int16Array([300]).buffer).toString('base64') } }] } } };
  ws.receive(audio);
  v.hook.interrupt();
  const count = ws.sent.length;
  v.hook.say('New question');
  assert.equal(ws.sent.length, count);
  ws.receive(audio);
  assert.equal(v.playing.length, 1);
  ws.receive({ serverContent: { turnComplete: true } });
  assert.ok(ws.sent.at(-1).realtimeInput.text.endsWith('New question'));
  ws.receive(audio);
  assert.equal(v.playing.length, 2);
});

test('a single socket closure falls back once and stale replies stay discarded', async () => {
  const v = await connected(), ws = v.sockets[0];
  v.nodes[0].port.onmessage({ data: new Int16Array([5000]).buffer });
  ws.receive({ toolCall: { functionCalls: [{ id: 'turn-1', name: 'cheppu_turn', args: { utterance: 'Lakshmi' } }] } });
  ws.onclose();
  ws.onerror();
  assert.equal(v.fallbacks, 1);
  assert.equal(v.hook.active(), false);
  assert.equal(v.tools[0].current(), false);
  await v.hook.start({ ws_url: 'wss://example.invalid', token: 'fake', setup: {} }, 'Hello', 'new-session');
  ws.onerror();
  assert.equal(v.fallbacks, 1);
  assert.equal(v.hook.active(), true);
});

test('closing a pending microphone request prevents a late Live startup', async () => {
  let resolveMic, stopped = false;
  const v = voice(() => new Promise((resolve) => { resolveMic = resolve; }));
  const starting = v.hook.start({ ws_url: 'wss://example.invalid', token: 'fake', setup: {} }, 'Hello', 'one');
  v.hook.close();
  resolveMic({ getTracks: () => [{ stop() { stopped = true; } }] });
  assert.equal(await starting, false);
  assert.equal(v.sockets.length, 0);
  assert.equal(stopped, true);
});
