const BASE = '/api';

// The server explains failures in `detail` (a string, or FastAPI's validation list); surface it, not "HTTP 400".
async function fail(r) {
  let detail = '';
  try {
    const j = await r.clone().json();
    detail = Array.isArray(j.detail) ? j.detail.map((d) => d.msg).join('; ') : String(j?.detail || '');
  } catch { /* empty or non-JSON body, e.g. a dead proxy */ }
  return Object.assign(new Error(detail.trim() || `HTTP ${r.status}`), { status: r.status });
}

async function once(path, opts) {
  let r;
  try {
    r = await fetch(BASE + path, opts);
  } catch {
    throw new Error('Could not reach the server — is the backend running?');
  }
  if (!r.ok) throw await fail(r);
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
// service + answers: opened from a service page, so Cheppu starts with that service and keeps the eligibility answers.
export const createSession = (lang, from = {}) => req('/session', json('POST', { lang, speak: 'later', ...from }));
export const getSession = (id) => req(`/session/${id}`);
export const getLive = (id) => req(`/session/${id}/live`, { method: 'POST' });
export const sendText = (id, text, event = 'text', lang, speak = true, ageBand) =>
  req(`/session/${id}/text`, json('POST', { text, event, ...(lang && { lang }), speak: speak ? 'later' : false, ...(ageBand && { age_band: ageBand }) }));
export const getSpeech = (id) => req(`/session/${id}/speech`);
export const ask = (id, question) => req(`/session/${id}/ask`, json('POST', { question }));
export const deleteSession = (id) => req(`/session/${id}`, { method: 'DELETE' });
export const letterUrl = (id) => `${BASE}/session/${id}/letter.pdf`;
export const letterDownloadUrl = (id) => `${letterUrl(id)}?download=1`;

// ---- identity verification: eligibility + photo of the ID (camera or upload) ----
export const getVerification = (id) => req(`/session/${id}/verify`);
export const skipVerification = (id) => req(`/session/${id}/verify/skip`, { method: 'POST' });
export async function verifyDocument(id, file) {
  const fd = new FormData();
  fd.append('file', file, 'id-photo.jpg');
  return req(`/session/${id}/verify/document`, { method: 'POST', body: fd });
}

export function sendAudio(id, blob) {
  const fd = new FormData();
  fd.append('file', blob, 'speech.wav');
  return req(`/session/${id}/audio?speak=later`, { method: 'POST', body: fd });
}

// ---- form agent: describe a problem, get the right govt PDF filled ----
export const listForms = () => req('/forms');
export const matchForm = (problem, lang) => req('/forms/match', json('POST', { problem, lang }));
export const openForm = (form_id, lang) => req('/forms/prepare', json('POST', { form_id, lang })); // {form, labels}
// Public portal API, no sign-in needed.
export const listServices = (lang) => req(`/services?lang=${lang}`);
export const getContact = () => req('/contact', { signal: AbortSignal.timeout(10000) });
export const requestCallback = (body, signal) => req('/callbacks', { ...json('POST', body), signal });
export const checkEligibility = (key, body) => req(`/services/${key}/eligibility`, json('POST', body)); // {answers, text, lang}
export const listNotices = () => req('/notices');
export const askOffice = (question, lang, signal, history = [], conversation_id, input_mode = 'text') => once('/ask', { ...json('POST', { question, lang, history: history.map(({ question, answer }) => ({ question, answer: answer.slice(0, 4000) })), conversation_id, input_mode, page: location.pathname + location.search + location.hash }), signal });
export const deleteChat = (id) => once(`/ask/${id}`, { method: 'DELETE' });
export const listMeetings = () => req('/meetings');
export const askMeeting = (id, question, name, lang) => req(`/meetings/${id}/questions`, json('POST', { question, name, lang }));
// Fill works from a saved record ({record_id}) or saves the answers first ({form_id, values, ...}).
export async function fillForm(body, inline = true) {
  const r = await fetch(`${BASE}/forms/fill${inline ? '?inline=1' : ''}`, json('POST', body));
  if (!r.ok) throw await fail(r);
  return { blob: await r.blob(), record: r.headers.get('x-record-id'), ref: r.headers.get('x-reference') };
}
