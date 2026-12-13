import { Room, RoomEvent, Track, ParticipantKind, RpcError } from 'livekit-client';

// One room per citizen conversation. No provider secret is sent to this client.
export function createLiveKitVoice(options) {
  let current = null;
  const cancel = (s, id) => {
    for (const [key, ticket] of s.calls) if (!id || key === id) {
      s.calls.delete(key); ticket.finish({ say: '' });
    }
  };
  const close = () => {
    const s = current; current = null;
    if (!s) return;
    s.rejectReady?.(new Error('Voice closed'));
    clearTimeout(s.timer); clearInterval(s.levelTimer); cancel(s);
    s.audio.forEach((el, track) => { track.detach(el); el.pause(); el.remove(); });
    s.audio.clear();
    // disconnect stops published microphone tracks, including on a late connect.
    void s.room.disconnect().catch(() => {});
    options().speech.current = { audio: null, synth: false, boundaryAt: 0 };
  };
  const fallback = (s) => { if (current === s) { close(); if (s.started) options().onFallback({ paused: s.paused }); } };
  const control = (s, action, text) => {
    s.commands = s.commands.catch(() => {}).then(async () => {
      if (current !== s || !s.agent) return;
      await s.room.localParticipant.performRpc({ destinationIdentity: s.agent.identity,
        method: 'cheppu.control', payload: JSON.stringify({ action, text }), responseTimeout: 10000 });
    }).catch(() => fallback(s));
    return s.commands;
  };
  const mute = (s, value) => {
    // Local gating takes effect immediately; serialize SDK changes for rapid pause/resume.
    s.room.localParticipant.audioTrackPublications.forEach((pub) => {
      if (pub.track?.mediaStreamTrack) pub.track.mediaStreamTrack.enabled = !value;
    });
    s.micChanges = s.micChanges.catch(() => {}).then(() => {
      if (current === s) return s.room.localParticipant.setMicrophoneEnabled(!s.paused);
    }).catch(() => fallback(s));
  };
  const pause = (hold) => {
    const s = current; if (!s) return;
    s.paused = true; mute(s, true);
    if (!hold) { cancel(s); s.audio.forEach((el) => { el.muted = true; }); }
    void control(s, hold ? 'hold' : 'pause'); options().onStatus('idle');
  };
  return {
    async start(live, reply) {
      close();
      const room = new Room({ audioCaptureDefaults: { echoCancellation: true, noiseSuppression: true, autoGainControl: true } });
      const s = { room, audio: new Map(), calls: new Map(), started: false, paused: false,
        commands: Promise.resolve(), micChanges: Promise.resolve(), agent: null, done: false };
      current = s;
      const valid = () => current === s;
      const isAgent = (p) => p?.kind === ParticipantKind.AGENT && p.attributes?.['lk.agent.name'] === live.agent_name;
      const ready = new Promise((resolve, reject) => {
        s.resolveReady = resolve; s.rejectReady = reject;
        s.timer = setTimeout(() => reject(new Error('Voice agent unavailable')), 10000);
      });
      // Handle a timeout even while connect or microphone permission is still pending.
      ready.catch(() => {});
      const observe = (p) => {
        if (!valid() || !isAgent(p)) return;
        s.agent = p;
        if (p.attributes?.['cheppu.voice'] === 'ready') { clearTimeout(s.timer); s.resolveReady(); }
        if (!s.started || s.paused) return;
        const state = p.attributes?.['lk.agent.state'];
        if (state === 'listening' && s.done) { fallback(s); return; }
        if (['listening', 'thinking', 'speaking'].includes(state)) options().onStatus(state);
      };
      room.on(RoomEvent.ParticipantConnected, observe);
      room.on(RoomEvent.ParticipantAttributesChanged, (_attrs, p) => observe(p));
      room.on(RoomEvent.ParticipantDisconnected, (p) => { if (p.identity === s.agent?.identity) fallback(s); });
      room.on(RoomEvent.Disconnected, () => fallback(s));
      room.on(RoomEvent.Reconnecting, () => { if (valid()) options().onStatus('connecting'); });
      room.on(RoomEvent.Reconnected, () => { if (s.agent) observe(s.agent); });
      room.on(RoomEvent.DataReceived, (data, p, _kind, topic) => {
        if (!valid() || !isAgent(p) || topic !== 'cheppu.voice') return;
        try { const msg = JSON.parse(new TextDecoder().decode(data)); if (msg.action === 'cancel') cancel(s, msg.id); } catch {}
      });
      room.on(RoomEvent.TrackSubscribed, (track, _publication, p) => {
        if (!valid() || !isAgent(p) || track.kind !== Track.Kind.Audio) return;
        const el = track.attach(); el.hidden = true; el.muted = s.paused;
        document.body.appendChild(el); s.audio.set(track, el);
        options().speech.current = { audio: el, synth: false, boundaryAt: performance.now() };
        el.play().catch(() => fallback(s));
      });
      room.on(RoomEvent.TrackUnsubscribed, (track) => {
        const el = s.audio.get(track); if (el) { track.detach(el); el.remove(); s.audio.delete(track); }
      });
      room.localParticipant.registerRpcMethod('cheppu.tool', async (data) => {
        const p = room.remoteParticipants.get(data.callerIdentity);
        if (!valid() || !isAgent(p)) throw new RpcError(1500, 'Not authorized');
        const call = JSON.parse(data.payload);
        if (!['cheppu_turn', 'cheppu_ask'].includes(call.name)) throw new RpcError(1500, 'Unknown tool');
        if (s.paused) return JSON.stringify({ say: '' });
        return new Promise((resolve) => {
          const id = call.id || data.requestId;
          const ticket = { finish: (result) => { clearTimeout(ticket.timer); resolve(JSON.stringify(result)); } };
          s.calls.set(id, ticket);
          const active = () => valid() && s.calls.get(id) === ticket;
          ticket.timer = setTimeout(() => { if (active()) { cancel(s, id); fallback(s); } }, 28000);
          options().onStatus('thinking');
          Promise.resolve(options().onTool(call, (result) => {
            if (!active()) return;
            s.calls.delete(id); s.done = result.step === 'DONE'; ticket.finish(result);
          }, active)).catch(() => { if (active()) { cancel(s, id); fallback(s); } });
        });
      });
      try {
        await room.connect(live.url, live.token);
        if (!valid()) { await room.disconnect(); return false; }
        room.remoteParticipants.forEach(observe);
        await ready;
        if (!valid()) return false;
        await room.startAudio();
        await room.localParticipant.setMicrophoneEnabled(true);
        if (!valid()) { await room.disconnect(); return false; }
        s.started = true;
        s.levelTimer = setInterval(() => {
          if (!valid()) return;
          const value = s.agent?.audioLevel || 0;
          options().speech.current.level = value; options().onLevel(value);
        }, 100);
        await control(s, 'say', reply || '');
        return valid();
      } catch { if (valid()) close(); return false; }
    },
    close,
    active: () => !!current?.started,
    say(text) { const s = current; if (!s?.started) return false; s.audio.forEach((el) => { el.muted = false; }); void control(s, 'say', text); return true; },
    hold: () => pause(true),
    pause: () => pause(false),
    resume() {
      const s = current; if (!s) return;
      s.paused = false; s.audio.forEach((el) => { el.muted = false; }); mute(s, false);
      void control(s, 'resume'); options().onStatus('listening');
    },
    interrupt() {
      const s = current; if (!s) return;
      cancel(s); void control(s, 'interrupt');
      if (!s.paused) options().onStatus('listening');
    },
  };
}
