import { useCallback, useRef } from 'react';
import * as officer from '../avatar/liveOfficer';

const SAY = 'Say exactly this text to the user, in the same language, with no additions, and do not call any tool: ';

const b64 = (buffer) => {
  const bytes = new Uint8Array(buffer); let binary = '';
  for (let i = 0; i < bytes.length; i += 0x8000) binary += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(binary);
};

export function useLiveVoice({ onStatus, onTool, onFallback, onLevel, speech }) {
  const state = useRef({ ws: null, stream: null, input: null, output: null, source: null, node: null, gain: null, paused: true, active: false, errors: 0, setupTimer: null, toolTimer: null, nextAt: 0, sources: new Set(), sawVoice: false, userSpoke: false, userText: '', awaitingTool: false, drift: false, held: false, level: 0, closeAfterTurn: false });
  const sayText = (text) => `${state.current.pace ? state.current.pace + ' ' : ''}${SAY}${text}`;
  const close = useCallback(() => {
    const s = state.current; s.active = false; clearTimeout(s.setupTimer); clearTimeout(s.toolTimer);
    try { s.ws?.close(); } catch {} try { s.node?.disconnect(); s.source?.disconnect(); s.gain?.disconnect(); } catch {}
    s.stream?.getTracks().forEach((t) => t.stop()); s.sources.forEach((x) => { try { x.stop(); } catch {} }); s.sources.clear();
    s.input?.close().catch(() => {}); s.output?.close().catch(() => {}); s.ws = s.node = s.source = s.stream = s.mute = null;
  }, []);
  const start = useCallback(async (live, reply, sid) => {
    const s = state.current; close();
    s.closeAfterTurn = false; s.userSpoke = false; s.pace = '';
    try {
      s.stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true } });
      s.input = new AudioContext({ sampleRate: 16000 }); s.output = new AudioContext({ sampleRate: 24000 });
      await Promise.all([s.input.resume(), s.output.resume(), s.input.audioWorklet.addModule('/live-mic.worklet.js')]);
      const ws = new WebSocket(`${live.ws_url}?access_token=${encodeURIComponent(live.token)}`); s.ws = ws; ws.binaryType = 'arraybuffer';
      s.active = true; s.paused = true;
      const sendReply = (msg) => { if (ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify(msg)); };
      // After the letter is done Live closes; the HTTP recorder keeps listening for "print".
      // While 'held' (the verification sheet is open) the mic never resumes, even after audio
      // drains — the pending question must not be asked or heard in the background.
      const finishAudio = () => { if (s.paused && s.active && s.sources.size === 0) { if (s.closeAfterTurn) { close(); onFallback(); return; } if (s.held) return; s.paused = false; onStatus('listening'); } };
      const handle = (raw) => {
        let msg; try { msg = JSON.parse(raw); } catch { return; }
        if (msg.setupComplete) {
          clearTimeout(s.setupTimer);
          sendReply({ realtimeInput: { text: sayText(reply || '') } });
          return;
        }
        const content = msg.serverContent;
        if (content?.inputTranscription?.text) {
          s.userText += content.inputTranscription.text;
          if (s.sawVoice) s.awaitingTool = true;
        }
        if (content?.interrupted) { officer.interrupt(); s.sources.forEach((x) => { try { x.stop(); } catch {} }); s.sources.clear(); s.nextAt = s.output.currentTime; s.paused = false; onStatus('listening'); }
        for (const part of content?.modelTurn?.parts || []) if (part.inlineData?.data) {
          if (s.awaitingTool) { s.drift = true; continue; }
          const bytes = Uint8Array.from(atob(part.inlineData.data), (c) => c.charCodeAt(0));
          const pcm = new Int16Array(bytes.buffer); const audio = s.output.createBuffer(1, pcm.length, 24000); const ch = audio.getChannelData(0);
          for (let i = 0; i < pcm.length; i++) ch[i] = pcm[i] / 32768;
          // With the video officer live, her room audio is the voice; Cheppu's copy keeps the timing but is silent.
          const viaOfficer = officer.sendPcm(pcm);
          if (viaOfficer && !s.mute) { s.mute = s.output.createGain(); s.mute.gain.value = 0; s.mute.connect(s.output.destination); }
          const src = s.output.createBufferSource(); src.buffer = audio; const analyser = s.output.createAnalyser(); analyser.fftSize = 512; src.connect(analyser); analyser.connect(viaOfficer ? s.mute : s.output.destination);
          speech.current = { audio: null, synth: false, boundaryAt: performance.now(), analyser, level: 0 };
          const buf = new Float32Array(analyser.fftSize); const poll = () => { if (!s.sources.has(src)) return; analyser.getFloatTimeDomainData(buf); s.level = speech.current.level = Math.sqrt(buf.reduce((n, v) => n + v * v, 0) / buf.length) * 7; onLevel(s.level); requestAnimationFrame(poll); }; requestAnimationFrame(poll);
          src.onended = () => { s.sources.delete(src); finishAudio(); }; src.start(Math.max(s.output.currentTime, s.nextAt)); s.nextAt = Math.max(s.output.currentTime, s.nextAt) + audio.duration; s.sources.add(src); s.paused = true; s.sawVoice = false; clearTimeout(s.toolTimer); s.toolTimer = null; onStatus('speaking');
        }
        if (content?.turnComplete) {
          officer.endTurn();
          if (s.drift) {
            s.drift = false; s.awaitingTool = false;
            const text = s.userText.trim(); s.userText = '';
            if (text) onTool({ id: null, name: 'cheppu_turn', args: { utterance: text } }, (response) => {
              if (response.pace) s.pace = response.pace; if (response.step === 'DONE') s.closeAfterTurn = true;
              if (response.say) sendReply({ realtimeInput: { text: sayText(response.say) } });
            });
          }
          s.paused = true; finishAudio();
        }
        if (msg.toolCall?.functionCalls) {
          clearTimeout(s.toolTimer); s.toolTimer = null; s.sawVoice = false;
          s.awaitingTool = false; s.drift = false; s.userText = '';
          // Guard: a tool call before the user has spoken is the model echoing our greeting, not user input.
          if (!s.userSpoke) { for (const call of msg.toolCall.functionCalls) sendReply({ toolResponse: { functionResponses: [{ id: call.id, name: call.name, response: { say: '' } }] } }); return; }
          for (const call of msg.toolCall.functionCalls) onTool(call, (response) => { if (response.pace) s.pace = response.pace; if (response.step === 'DONE') s.closeAfterTurn = true; sendReply({ toolResponse: { functionResponses: [{ id: call.id, name: call.name, response }] } }); });
        }
      };
      ws.onmessage = (e) => { if (typeof e.data === 'string') handle(e.data); else if (e.data instanceof ArrayBuffer) handle(new TextDecoder().decode(e.data)); else e.data.text().then(handle); };
      ws.onopen = () => {
        ws.send(JSON.stringify(live.setup));
        s.setupTimer = setTimeout(() => { close(); onFallback(); }, 12000);
        s.source = s.input.createMediaStreamSource(s.stream); s.node = new AudioWorkletNode(s.input, 'cheppu-live-mic'); s.gain = s.input.createGain(); s.gain.gain.value = 0;
        s.node.port.onmessage = (e) => {
          if (ws.readyState !== WebSocket.OPEN) return;
          // While muted (model speaking / tool running) send silence: Live closes idle sessions (1008 client inactivity).
          if (s.paused) { ws.send(JSON.stringify({ realtimeInput: { audio: { data: b64(new Int16Array(e.data.byteLength / 2).buffer), mimeType: 'audio/pcm;rate=16000' } } })); return; }
          const pcm = new Int16Array(e.data); let sum = 0;
          for (let i = 0; i < pcm.length; i++) sum += pcm[i] * pcm[i];
          const rms = Math.sqrt(sum / (pcm.length || 1)) / 32768;
          if (rms > 0.012) { s.sawVoice = true; s.userSpoke = true; if (s.userText) s.awaitingTool = true; clearTimeout(s.toolTimer); s.toolTimer = null; }
          else if (s.sawVoice && !s.toolTimer) s.toolTimer = setTimeout(() => { close(); onFallback(); }, 5900);
          ws.send(JSON.stringify({ realtimeInput: { audio: { data: b64(e.data), mimeType: 'audio/pcm;rate=16000' } } }));
        };
        s.source.connect(s.node); s.node.connect(s.gain); s.gain.connect(s.input.destination);
      };
      ws.onerror = () => { s.errors++; if (s.errors >= 2) { close(); onFallback(); } };
      ws.onclose = () => { if (s.active) { s.errors++; if (s.errors >= 2) { close(); onFallback(); } } };
      return true;
    } catch { close(); onFallback(); return false; }
  }, [close, onFallback, onLevel, onStatus, onTool, speech]);
  const say = useCallback((text) => {
    const s = state.current; if (!s.active || s.ws?.readyState !== WebSocket.OPEN) return false;
    s.paused = true;
    s.ws.send(JSON.stringify({ realtimeInput: { text: sayText(text) } }));
    return true;
  }, []);
  return { start, close, say, active: () => state.current.active,
    // Held (the verification sheet is open): stop hearing, let the current speech finish,
    // stay silent after. Resume returns the mic the moment the sheet closes.
    hold: () => { const s = state.current; s.held = true; s.paused = true; onStatus('idle'); },
    resume: () => { const s = state.current; s.held = false; if (s.active && s.paused && s.sources.size === 0) { s.paused = false; onStatus('listening'); } },
    pause: () => { const s = state.current; s.paused = true; onStatus('idle'); }, interrupt: () => { officer.interrupt(); const s = state.current; s.paused = false; s.sources.forEach((x) => { try { x.stop(); } catch {} }); s.sources.clear(); } };
}
