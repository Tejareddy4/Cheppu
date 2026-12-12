const BASE = '/api';

async function once(path, opts) {
  const r = await fetch(BASE + path, opts);
  if (!r.ok) {
    const e = new Error('HTTP ' + r.status);
    e.status = r.status;
    throw e;
  }
  return r.json();
}

// Retry once on network failure or 5xx; 4xx (e.g. 404 gone) is returned immediately.
async function req(path, opts) {
  try {
    return await once(path, opts);
  } catch (e) {
    if (e.status && e.status < 500) throw e;
    return once(path, opts);
  }
}

const json = (method, body) => ({
  method,
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify(body),
});

// Fire and forget on page load: wakes the server, its database and its AI connections before the first turn.
export const warm = () => fetch(BASE + '/warm').catch(() => {});
// speak "later": the reply text comes back at once; its voice is fetched with getSpeech while it is shown.
export const createSession = (lang) => req('/session', json('POST', { lang, speak: 'later' }));
export const getSession = (id) => req(`/session/${id}`);
export const getLive = (id) => req(`/session/${id}/live`, { method: 'POST' });
export const sendText = (id, text, event = 'text', lang, speak = true, ageBand) =>
  req(`/session/${id}/text`, json('POST', { text, event, ...(lang && { lang }), speak: speak ? 'later' : false, ...(ageBand && { age_band: ageBand }) }));
export const getSpeech = (id) => req(`/session/${id}/speech`);
export const ask = (id, question) => req(`/session/${id}/ask`, json('POST', { question }));
export const deleteSession = (id) => req(`/session/${id}`, { method: 'DELETE' });
export const letterUrl = (id) => `${BASE}/session/${id}/letter.pdf`;
export const letterDownloadUrl = (id) => `${letterUrl(id)}?download=1`;

export function sendAudio(id, blob) {
  const fd = new FormData();
  fd.append('file', blob, 'speech.wav');
  return req(`/session/${id}/audio?speak=later`, { method: 'POST', body: fd });
}
