import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';
import test from 'node:test';

const source = readFileSync(new URL('../src/livekitVoice.js', import.meta.url), 'utf8')
  .replace(/^import .*;\r?\n/gm, '').replace('export function', 'function');
const tick = () => new Promise((resolve) => setImmediate(resolve));

function harness({ connect, rpcDelay = 0 } = {}) {
  const rooms = [], calls = [], statuses = [], mic = [], tools = [], elements = [], fallbackStates = [];
  let fallbacks = 0;
  const agent = { identity: 'agent-1', kind: 4, attributes: { 'lk.agent.name': 'test-agent', 'cheppu.voice': 'ready', 'lk.agent.state': 'listening' } };
  class Room {
    events = {}; remoteParticipants = new Map([[agent.identity, agent]]);
    localParticipant = {
      audioTrackPublications: new Map(),
      registerRpcMethod: (_name, handler) => { this.tool = handler; },
      performRpc: async (data) => {
        calls.push(JSON.parse(data.payload));
        if (!rpcDelay) return 'ok';
        // The JS SDK's timeout is milliseconds (the Python SDK uses seconds).
        return new Promise((resolve, reject) => setTimeout(() => {
          if (rpcDelay > data.responseTimeout) reject(new Error('RPC timeout'));
          else resolve('ok');
        }, rpcDelay));
      },
      setMicrophoneEnabled: async (enabled) => { mic.push(enabled); },
    };
    constructor() { rooms.push(this); }
    on(name, fn) { this.events[name] = fn; }
    async connect() { if (connect) await connect(); }
    async startAudio() {}
    async disconnect() { this.disconnected = true; this.events.Disconnected?.(); }
  }
  const ctx = vm.createContext({ Room, RoomEvent: new Proxy({}, { get: (_t, name) => name }),
    ParticipantKind: { AGENT: 4 }, Track: { Kind: { Audio: 'audio' } }, RpcError: Error,
    setTimeout, clearTimeout, setInterval, clearInterval, TextDecoder,
    performance: { now: () => 1 }, document: { body: { appendChild: (el) => elements.push(el) } },
  });
  vm.runInContext(source, ctx);
  const controller = ctx.createLiveKitVoice(() => ({ speech: { current: {} }, onLevel() {},
    onStatus: (state) => statuses.push(state), onFallback: (state) => { fallbacks++; fallbackStates.push(state); },
    onTool: (call, respond, current) => { tools.push({ call, respond, current }); },
  }));
  return { controller, agent, rooms, calls, statuses, mic, tools, elements, fallbackStates, get fallbacks() { return fallbacks; } };
}
const config = { transport: 'livekit', url: 'wss://test.invalid', token: 'test-token', agent_name: 'test-agent' };

test('microphone stays enabled during agent speech; pause and resume gate it', async () => {
  const h = harness();
  try {
    assert.equal(await h.controller.start(config, 'Hello'), true);
    h.agent.attributes['lk.agent.state'] = 'speaking';
    h.rooms[0].events.ParticipantAttributesChanged({}, h.agent);
    assert.equal(h.statuses.at(-1), 'speaking');
    assert.equal(h.mic.at(-1), true);
    h.controller.pause(); await tick();
    assert.equal(h.mic.at(-1), false);
    assert.equal(h.calls.at(-1).action, 'pause');
    h.controller.resume(); await tick();
    assert.equal(h.mic.at(-1), true);
    assert.equal(h.calls.at(-1).action, 'resume');
  } finally { h.controller.close(); }
});

test('only the dispatched agent may invoke tools; an interruption invalidates late results', async () => {
  const h = harness();
  try {
    await h.controller.start(config, 'Hello');
    const room = h.rooms[0];
    await assert.rejects(room.tool({ callerIdentity: 'stranger', payload: '{}' }));
    const response = room.tool({ callerIdentity: h.agent.identity, payload: JSON.stringify({ id: 'one', name: 'cheppu_turn', args: { utterance: 'hello' } }) });
    assert.equal(h.tools[0].current(), true);
    h.controller.interrupt();
    assert.equal(h.tools[0].current(), false);
    h.tools[0].respond({ say: 'stale reply' });
    assert.equal(JSON.parse(await response).say, '');
    await tick(); assert.equal(h.calls.at(-1).action, 'interrupt');
  } finally { h.controller.close(); }
});

test('agent tool cancellation is scoped to its request, and disconnect falls back once', async () => {
  const h = harness();
  await h.controller.start(config, 'Hello');
  const room = h.rooms[0];
  const one = room.tool({ callerIdentity: h.agent.identity, payload: JSON.stringify({ id: 'one', name: 'cheppu_ask' }) });
  const two = room.tool({ callerIdentity: h.agent.identity, payload: JSON.stringify({ id: 'two', name: 'cheppu_ask' }) });
  room.events.DataReceived(Buffer.from('{"action":"cancel","id":"one"}'), h.agent, null, 'cheppu.voice');
  assert.equal(h.tools[0].current(), false); assert.equal(h.tools[1].current(), true);
  room.events.Disconnected(); room.events.Disconnected();
  await Promise.all([one, two]);
  assert.equal(h.fallbacks, 1); assert.equal(h.controller.active(), false);
});

test('closing a pending connection cannot acquire the microphone later', async () => {
  let resolveConnect;
  const h = harness({ connect: () => new Promise((resolve) => { resolveConnect = resolve; }) });
  const start = h.controller.start(config, 'Hello');
  h.controller.close(); resolveConnect();
  assert.equal(await start, false);
  assert.equal(h.mic.length, 0);
  assert.equal(h.rooms[0].disconnected, true);
});

test('verification hold finishes existing playback but refuses new form turns', async () => {
  const h = harness();
  try {
    await h.controller.start(config, 'Hello');
    h.controller.hold(); await tick();
    const response = await h.rooms[0].tool({ callerIdentity: h.agent.identity, payload: '{"name":"cheppu_turn"}' });
    assert.equal(JSON.parse(response).say, '');
    assert.equal(h.tools.length, 0);
    assert.equal(h.calls.at(-1).action, 'hold');
  } finally { h.controller.close(); }
});

test('connection loss during pause preserves the pause instead of reopening a microphone', async () => {
  const h = harness();
  await h.controller.start(config, 'Hello');
  h.controller.pause(); await tick();
  h.rooms[0].events.Disconnected();
  assert.equal(h.fallbackStates[0].paused, true);
  assert.equal(h.mic.at(-1), false);
});

test('a normal network round trip does not immediately time out the greeting', async () => {
  const h = harness({ rpcDelay: 30 });
  try {
    assert.equal(await h.controller.start(config, 'Hello'), true);
    assert.equal(h.fallbacks, 0);
  } finally { h.controller.close(); }
});
