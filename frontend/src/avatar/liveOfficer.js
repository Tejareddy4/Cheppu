// Live video officer (LemonSlice). Cheppu's reply audio goes in over a WebSocket; a lip-synced
// half-body video (eyes, head, hand gestures) and her in-sync voice come back through a LiveKit room.
// Everything here fails soft: if anything is missing or breaks, isLive() is false and the SVG avatar shows.

const CHUNK_MS = 90; // LemonSlice wants ~80-100 ms chunks
const disabled = new URLSearchParams(window.location.search).get('avatar') === 'svg';

const st = { starting: null, room: null, ws: null, beat: null, video: null, rate: 24000, pending: false, waiters: [], listeners: new Set() };
let audioEl = null;
const notify = () => st.listeners.forEach((f) => f());

export const subscribe = (f) => { st.listeners.add(f); return () => st.listeners.delete(f); };
export const videoTrack = () => st.video;
export const isLive = () => !!(st.video && st.ws?.readyState === WebSocket.OPEN);

function settle() { st.pending = false; st.waiters.splice(0).forEach((f) => f()); }

function teardown() {
  clearInterval(st.beat);
  try { st.ws?.close(); } catch {}
  st.room?.disconnect().catch(() => {});
  st.ws = st.room = st.video = null;
  settle();
  notify();
}

// Call from a user tap (the first language pick, the mic). Safe to call often.
export function ensureOfficer() {
  if (disabled || isLive() || st.starting) return st.starting;
  st.starting = (async () => {
    try {
      const res = await fetch('/api/avatar/session', { method: 'POST' });
      if (!res.ok) return false;
      const s = await res.json();
      if (!s.enabled) return false;
      st.rate = s.sample_rate || 24000;
      // Loaded on demand: the WebRTC client is large and the start screen doesn't need it.
      const { Room, RoomEvent, Track } = await import('livekit-client');

      const room = new Room({ adaptiveStream: true });
      st.room = room;
      room.on(RoomEvent.TrackSubscribed, (track) => {
        if (track.kind === Track.Kind.Video) { st.video = track; notify(); }
        if (track.kind === Track.Kind.Audio) {
          if (!audioEl) { audioEl = document.createElement('audio'); audioEl.autoplay = true; document.body.appendChild(audioEl); }
          track.attach(audioEl);
        }
      });
      room.on(RoomEvent.Disconnected, teardown);
      await room.connect(s.livekit_url, s.viewer_token);
      room.startAudio().catch(() => {});

      const ws = new WebSocket(s.websocket_address);
      await new Promise((ok, fail) => { ws.onopen = ok; ws.onerror = fail; setTimeout(fail, 10000); });
      st.ws = ws;
      ws.onmessage = (e) => { try { if (JSON.parse(e.data).command === 'playback_finished') settle(); } catch {} };
      ws.onclose = teardown; // idle timeout or provider error: back to the SVG avatar; the next tap restarts her
      st.beat = setInterval(() => ws.readyState === WebSocket.OPEN && ws.send(JSON.stringify({ command: 'heartbeat' })), 15000);
      notify();
      return true;
    } catch {
      teardown();
      return false;
    } finally {
      st.starting = null;
    }
  })();
  return st.starting;
}

const b64 = (i16) => {
  const u8 = new Uint8Array(i16.buffer, i16.byteOffset, i16.byteLength); let bin = '';
  for (let i = 0; i < u8.length; i += 0x8000) bin += String.fromCharCode(...u8.subarray(i, i + 0x8000));
  return btoa(bin);
};

// Raw PCM16 mono at 24 kHz (Gemini Live chunks already are).
export function sendPcm(i16) {
  if (!isLive()) return false;
  const per = Math.round((st.rate * CHUNK_MS) / 1000);
  for (let i = 0; i < i16.length; i += per) {
    st.ws.send(JSON.stringify({ command: 'audio', audio: b64(i16.subarray(i, i + per)), sampleRate: st.rate, encoding: 'PCM16' }));
  }
  st.pending = true;
  return true;
}

// Once per reply, after its last chunk; without it she can freeze.
export function endTurn() { if (isLive()) st.ws.send(JSON.stringify({ command: 'audio_end' })); }

export function interrupt() {
  if (isLive()) st.ws.send(JSON.stringify({ command: 'interrupt' }));
  settle();
}

// A TTS reply (base64 WAV/MP3): decode, resample to 24 kHz mono, send as one turn.
export async function sendEncoded(base64) {
  if (!isLive()) return false;
  try {
    const bytes = Uint8Array.from(atob(base64), (c) => c.charCodeAt(0));
    const Ctx = window.AudioContext || window.webkitAudioContext;
    const tmp = new Ctx();
    const decoded = await tmp.decodeAudioData(bytes.buffer);
    tmp.close().catch(() => {});
    const off = new OfflineAudioContext(1, Math.ceil(decoded.duration * st.rate), st.rate);
    const src = off.createBufferSource(); src.buffer = decoded; src.connect(off.destination); src.start();
    const f32 = (await off.startRendering()).getChannelData(0);
    const i16 = new Int16Array(f32.length);
    for (let i = 0; i < f32.length; i++) i16[i] = Math.max(-1, Math.min(1, f32[i])) * 0x7fff;
    sendPcm(i16);
    endTurn();
    return true;
  } catch {
    return false;
  }
}

// Resolves when she finishes the current reply (or after maxMs), so the mic doesn't open while she's still talking.
export function waitDone(maxMs = 4000) {
  if (!st.pending || !isLive()) return Promise.resolve();
  return new Promise((ok) => { st.waiters.push(ok); setTimeout(ok, maxMs); });
}
