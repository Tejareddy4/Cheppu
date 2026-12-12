// Cheppu civic services demo: a mock of the flow, stored in the browser only.
(() => {
  const D = window.DEMO;
  const KEY = 'cheppu-civic-demo-v2';
  const STATUS = { filed: 'Filed', seen: 'Seen by office', in_progress: 'In progress', resolved: 'Resolved' };
  const STATUS_TE = { filed: 'నమోదైంది', seen: 'కార్యాలయం చూసింది', in_progress: 'పని జరుగుతోంది', resolved: 'పరిష్కారమైంది' };
  const $ = (s, r = document) => r.querySelector(s);
  const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

  // ---------- storage (stands in for the backend) ----------
  const fresh = () => ({ cases: structuredClone(D.seedCases), appointments: [], contacts: structuredClone(D.extraContacts), campaigns: [], calls: structuredClone(D.seedCalls), seq: 430 });
  let db = load();
  function load() { try { const d = JSON.parse(localStorage.getItem(KEY)) || fresh(); d.calls ||= []; return d; } catch { return fresh(); } }
  function save() { try { localStorage.setItem(KEY, JSON.stringify(db)); } catch { /* storage unavailable: keep in memory */ } }
  const nextRef = () => `CHP-2412-${String(++db.seq).padStart(4, '0')}`;
  const findCase = (q) => {
    const digits = q.replace(/\D/g, '');
    return db.cases.find((c) => c.ref.replace(/\D/g, '').endsWith(digits.slice(-4)) && digits.length >= 4 && q.toUpperCase().includes('CHP'))
      || db.cases.slice().reverse().find((c) => digits.length >= 10 && c.mobile.replace(/\D/g, '') === digits.slice(-10));
  };

  // ---------- speech (optional, browser voice) ----------
  function speak(text) {
    if (!$('#speak').checked || !window.speechSynthesis) return;
    const u = new SpeechSynthesisUtterance(text);
    u.lang = /[ఀ-౿]/.test(text) ? 'te-IN' : 'en-IN';
    speechSynthesis.cancel(); speechSynthesis.speak(u);
  }
  // Browser speech recognition stands in for Sarvam saaras:v4. Chrome and Edge only; needs mic permission.
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  function listen(lang, btn, onText, onError) {
    if (!SR) { onError('This browser has no speech recognition. Use Chrome, or type instead.'); return; }
    const r = new SR(); r.lang = lang; r.interimResults = false; r.maxAlternatives = 1;
    const label = btn.textContent; btn.textContent = '● Listening…'; btn.disabled = true;
    const done = () => { btn.textContent = label; btn.disabled = false; };
    r.onresult = (e) => { done(); onText(e.results[0][0].transcript); };
    r.onerror = (e) => { done(); onError(e.error === 'not-allowed' ? 'Microphone blocked. Allow it in the browser, or type instead.' : `No speech heard (${e.error}).`); };
    r.onend = done;
    try { r.start(); } catch { done(); onError('Could not start the microphone.'); }
  }

  // ---------- tabs ----------
  const renderers = {};
  $('#tabs').addEventListener('click', (e) => {
    const t = e.target.dataset.tab; if (!t) return;
    document.querySelectorAll('#tabs button').forEach((b) => b.classList.toggle('on', b.dataset.tab === t));
    document.querySelectorAll('.tab').forEach((s) => s.classList.toggle('on', s.id === t));
    renderers[t]?.();
  });
  $('#reset').onclick = () => { db = fresh(); save(); citizenStart(); Object.values(renderers).forEach((r) => r()); };

  // ======================================================
  // 1. Grievance by voice
  // ======================================================
  let cz;
  $('#citizen').innerHTML = `
    <div class="grid">
      <div class="card">
        <h2>Talk to the Cheppu officer</h2>
        <p class="muted">Tap a suggested reply to play the citizen, or type your own. The officer asks, reads back, and saves only on "yes".</p>
        <div class="chat" id="cz-chat"></div>
        <div class="chips" id="cz-chips"></div>
        <form class="say" id="cz-say"><input id="cz-input" placeholder="Type what the citizen says…" autocomplete="off"><button type="button" class="btn alt" id="cz-mic" title="Speak (Telugu)">🎤</button><button class="btn">Say</button></form>
        <p class="muted" id="cz-mic-msg"></p>
        <p><button class="btn alt" id="cz-new">+ New citizen</button></p>
      </div>
      <div>
        <div class="card"><h2>Form being filled</h2><div id="cz-form"></div></div>
        <div class="card" style="margin-top:16px"><h2>Planner trace</h2><p class="muted">What the LangGraph planner decides at each turn (mocked).</p><div class="trace" id="cz-trace"></div></div>
      </div>
    </div>`;
  $('#cz-new').onclick = () => citizenStart();
  $('#cz-mic').onclick = () => listen('te-IN', $('#cz-mic'), (t) => { $('#cz-mic-msg').textContent = ''; czAnswer(t); }, (m) => { $('#cz-mic-msg').textContent = m; });
  $('#cz-say').onsubmit = (e) => { e.preventDefault(); const v = $('#cz-input').value.trim(); if (v) { $('#cz-input').value = ''; czAnswer(v); } };

  function bot(te, en) { addMsg('bot', te, en); speak(te); }
  function addMsg(who, text, sub) {
    const m = document.createElement('div'); m.className = `msg ${who}`;
    m.innerHTML = esc(text) + (sub ? `<small>${esc(sub)}</small>` : '');
    $('#cz-chat').append(m); $('#cz-chat').scrollTop = 1e9;
  }
  function trace(line) { const t = $('#cz-trace'); t.textContent += line + '\n'; t.scrollTop = 1e9; }
  function chips(list) {
    $('#cz-chips').innerHTML = '';
    list.forEach((c) => {
      const b = document.createElement('button'); b.className = 'chip' + (c.cls ? ' ' + c.cls : ''); b.textContent = c.label;
      b.onclick = () => czAnswer(c.value ?? c.label); $('#cz-chips').append(b);
    });
  }

  function citizenStart(channel = 'web', firstWords = '') {
    cz = { step: 'describe', type: null, data: { name: '', mobile: '', village: '', fields: {}, consent: null }, fi: 0, editing: false, channel };
    $('#cz-chat').innerHTML = ''; $('#cz-trace').textContent = '';
    trace('session started · state=DESCRIBE');
    bot('నమస్తే! నేను చెప్పు. మీ సమస్య ఏమిటో చెప్పండి.', 'Namaste! I am Cheppu. Tell me your problem.');
    chips([
      { label: 'మా అమ్మమ్మకు పెన్షన్ రావడం లేదు', value: 'My grandmother is not getting her pension (మా అమ్మమ్మకు పెన్షన్ రావడం లేదు)' },
      { label: 'మా వీధిలో నీళ్లు రావడం లేదు', value: 'We are not getting water in our street (మా వీధిలో నీళ్లు రావడం లేదు)' },
      { label: 'భూమి రికార్డులో నా పేరు తప్పు', value: 'My name is wrong in the land record (భూమి రికార్డులో నా పేరు తప్పు)' },
    ]);
    renderForm();
    if (firstWords) { trace(`handed over from the ${channel} line`); czAnswer(firstWords); }
  }

  function classify(text) {
    const t = text.toLowerCase(); let best = null, score = 0;
    for (const [k, v] of Object.entries(D.requestTypes)) {
      const s = v.keywords.filter((w) => t.includes(w.toLowerCase())).length;
      if (s > score) { score = s; best = k; }
    }
    return best;
  }

  function askCurrent() {
    const s = cz.step, rt = D.requestTypes[cz.type];
    if (s === 'name') { bot('మీ పేరు ఏమిటి?', 'What is your name?'); chips([{ label: 'Ramulu' }, { label: 'Saritha' }]); }
    else if (s === 'mobile') { bot('మీ మొబైల్ నంబర్ చెప్పండి.', 'Tell me your mobile number.'); chips([{ label: '90000 00031' }]); }
    else if (s === 'village') { bot('మీ గ్రామం ఏది?', 'Which is your village?'); chips(D.villages.map((v) => ({ label: v }))); }
    else if (s === 'field') { const f = rt.fields[cz.fi]; bot(f.q, f.en); chips(f.sample.map((x) => ({ label: x }))); }
    else if (s === 'consent') {
      bot('మీ గ్రామం సమావేశాలు, ఫిర్యాదు స్థితి గురించి చెప్పు మీకు ఫోన్ లేదా వాట్సాప్ చేయవచ్చా?', 'May Cheppu call or WhatsApp you about your village meetings and your complaint status?');
      chips([{ label: 'అవును / Yes', value: 'yes', cls: 'yes' }, { label: 'వద్దు / No', value: 'no', cls: 'no' }]);
    } else if (s === 'readback') readBack();
  }

  function readBack() {
    const rt = D.requestTypes[cz.type], d = cz.data;
    const parts = [`పేరు ${d.name}`, `మొబైల్ ${d.mobile.replace(/\s/g, '').split('').join(' ')}`, `గ్రామం ${d.village}`, ...rt.fields.map((f) => `${f.en.replace('?', '')}: ${d.fields[f.key]}`)];
    bot(`సరిచూసుకుందాం: ${rt.te}. ${parts.join(', ')}. ఇది సరైనదేనా?`, `Let me read it back: ${rt.label}. Is this correct?`);
    trace('state=CONFIRM_VALUE · confirmer agent reads every field back, digits one by one');
    chips([{ label: 'అవును, సరైనది / Yes', value: 'yes', cls: 'yes' }, { label: 'మార్చాలి / Change', value: 'no', cls: 'no' }]);
  }

  function advance() {
    const order = ['name', 'mobile', 'village', 'field', 'consent', 'readback'];
    if (cz.editing) { cz.editing = false; cz.step = 'readback'; }
    else if (cz.step === 'field' && cz.fi < D.requestTypes[cz.type].fields.length - 1) cz.fi++;
    else cz.step = order[order.indexOf(cz.step) + 1];
    trace(`state=${cz.step.toUpperCase()}${cz.step === 'field' ? ` · question agent asks "${D.requestTypes[cz.type].fields[cz.fi].key}"` : ''}`);
    renderForm(); askCurrent();
  }

  function czAnswer(text) {
    addMsg('me', text); $('#cz-chips').innerHTML = '';
    const yes = /^(yes|y|అవును|haa|ok)/i.test(text.trim());
    trace(`heard: "${text}"`);
    switch (cz.step) {
      case 'describe': {
        const t = classify(text);
        trace(`classifier agent → ${t || 'unknown'}`);
        if (!t) { bot('క్షమించండి, అర్థం కాలేదు. పెన్షన్, నీళ్లు లేదా భూమి సమస్యా?', 'Sorry, I did not follow. Is it pension, water or land?'); return; }
        cz.type = t; cz.step = 'confirm_type'; renderForm();
        bot(`ఇది "${D.requestTypes[t].te}" సమస్యా?`, `Is this about "${D.requestTypes[t].label}"?`);
        chips([{ label: 'అవును / Yes', value: 'yes', cls: 'yes' }, { label: 'కాదు / No', value: 'no', cls: 'no' }]);
        return;
      }
      case 'confirm_type':
        if (!yes) { cz.type = null; cz.step = 'describe'; renderForm(); bot('సరే, మళ్ళీ చెప్పండి.', 'Okay, please tell me again.'); return; }
        cz.step = 'name'; trace('state=COLLECT'); renderForm(); askCurrent(); return;
      case 'name': cz.data.name = text.trim(); break;
      case 'mobile': {
        const digits = text.replace(/\D/g, '');
        if (digits.length !== 10) { bot('పది అంకెల నంబర్ చెప్పండి.', 'Please say a 10-digit number.'); return; }
        cz.data.mobile = `${digits.slice(0, 5)} ${digits.slice(5)}`; break;
      }
      case 'village': cz.data.village = text.trim(); break;
      case 'field': cz.data.fields[D.requestTypes[cz.type].fields[cz.fi].key] = text.trim(); break;
      case 'consent': cz.data.consent = yes; trace(`consent recorded: ${yes}`); break;
      case 'readback':
        if (yes) return finish();
        bot('ఏది మార్చాలి?', 'What should I change?');
        cz.step = 'pick_edit';
        chips([{ label: 'Name', value: 'edit:name' }, { label: 'Mobile', value: 'edit:mobile' }, { label: 'Village', value: 'edit:village' },
          ...D.requestTypes[cz.type].fields.map((f, i) => ({ label: f.key, value: `edit:field:${i}` }))]);
        return;
      case 'pick_edit': {
        const [, what, i] = text.split(':'); cz.editing = true; cz.step = what; if (what === 'field') cz.fi = Number(i);
        renderForm(); askCurrent(); return;
      }
      case 'done': return;
    }
    advance();
  }

  function finish() {
    const c = { ref: nextRef(), type: cz.type, name: cz.data.name, mobile: cz.data.mobile, village: cz.data.village, fields: cz.data.fields,
      status: 'filed', channel: cz.channel, consent: !!cz.data.consent, created: new Date().toISOString().slice(0, 10), outputs: [] };
    db.cases.push(c); save(); cz.step = 'done'; cz.caseRef = c.ref;
    trace(`state=DRAFT → drafter agent writes the letter · saved case ${c.ref} (status=filed)`);
    trace('state=DONE');
    bot(`మీ ఫిర్యాదు నమోదైంది. మీ రిఫరెన్స్ నంబర్ ${c.ref.split('').join(' ')}. ${D.requestTypes[c.type].submit.te}`, `Your complaint is saved. Reference number ${c.ref}. ${D.requestTypes[c.type].submit.en}`);
    renderForm();
  }

  function renderForm() {
    const rt = cz.type && D.requestTypes[cz.type], d = cz.data;
    const row = (k, v) => `<dt>${esc(k)}</dt><dd>${v ? esc(v) : '<span class="muted">…</span>'}</dd>`;
    let html = `<div class="form"><dl>${row('Request', rt ? `${rt.label} (${rt.te})` : '')}${row('Send to', rt?.office)}${row('Name', d.name)}${row('Mobile', d.mobile)}${row('Village', d.village)}`;
    if (rt) rt.fields.forEach((f) => { html += row(f.en.replace('?', ''), d.fields[f.key]); });
    html += row('May contact', d.consent == null ? '' : d.consent ? 'Yes' : 'No') + '</dl></div>';
    if (cz.step === 'done') {
      const c = db.cases.find((x) => x.ref === cz.caseRef);
      html += `<h3>Reference number</h3><div class="ref">${esc(c.ref)}</div><p class="muted">Status: <span class="pill filed">${STATUS.filed}</span> · the office dashboard and phone helpline now see this case.</p>
        <h3>Where to submit it</h3><p>${esc(D.requestTypes[c.type].submit.en)}</p><p class="muted">${esc(D.requestTypes[c.type].submit.te)}</p>
        <h3>Three ways the letter leaves Cheppu</h3>
        <div class="outs">
          <button class="out" id="o-pdf"><b>⬇ PDF letter</b><span>View, print or save the letter</span></button>
          <a class="out" id="o-wa" target="_blank" rel="noopener" href="https://wa.me/?text=${encodeURIComponent(letterText(c))}"><b>WhatsApp</b><span>Opens WhatsApp with the letter; you pick who gets it</span></a>
          <button class="out" id="o-portal"><b>Portal upload</b><span id="o-portal-s">Queue for a Mee Seva operator (mock)</span></button>
        </div>`;
    }
    $('#cz-form').innerHTML = html;
    if (cz.step === 'done') {
      const c = db.cases.find((x) => x.ref === cz.caseRef);
      $('#o-pdf').onclick = () => openLetter(c);
      $('#o-wa').onclick = () => logOutput(c, 'whatsapp');
      $('#o-portal').onclick = () => { logOutput(c, 'portal_queue'); $('#o-portal-s').textContent = 'Queued. An operator submits it; nothing is uploaded in this demo.'; };
    }
  }
  function logOutput(c, kind) { c.outputs = [...new Set([...(c.outputs || []), kind])]; save(); trace(`output: ${kind} for ${c.ref}`); }

  function letterText(c) {
    const rt = D.requestTypes[c.type];
    const details = rt.fields.map((f) => `${f.en.replace('?', '')}: ${c.fields[f.key]}`).join('\n');
    return `To\nThe ${rt.office}\n\nSubject: ${rt.label} – ${c.village}\nReference: ${c.ref}\n\nRespected Sir/Madam,\n\nI, ${c.name}, resident of ${c.village}, request your help with the following:\n${details}\n\nKindly look into this and do the needful.\n\nYours faithfully,\n${c.name}\nMobile: ${c.mobile}\nDate: ${c.created}\n\n---\nWhere to submit: ${rt.submit.en}`;
  }
  function openLetter(c) {
    logOutput(c, 'pdf');
    $('#letter-body').textContent = letterText(c);
    $('#letter').showModal();
  }
  $('#letter-copy').onclick = async () => { try { await navigator.clipboard.writeText($('#letter-body').textContent); $('#letter-copy').textContent = 'Copied'; } catch { $('#letter-copy').textContent = 'Copy blocked'; } };
  $('#letter-print').onclick = () => { try { window.print(); } catch { /* blocked in some viewers */ } };
  $('#letter-close').onclick = () => { $('#letter').close(); $('#letter-copy').textContent = 'Copy text'; };

  // ======================================================
  // 2. Hospital booking
  // ======================================================
  let ap = { fac: D.facilities[0].id, day: null, slot: null };
  renderers.appointments = () => {
    const fac = D.facilities.find((f) => f.id === ap.fac);
    const days = [...Array(10)].map((_, i) => { const d = new Date(); d.setDate(d.getDate() + i + 1); return d; });
    const iso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
    if (!ap.day) ap.day = iso(days.find((d) => fac.days.includes(d.getDay())) || days[0]);
    const slots = []; for (let h = fac.from; h < fac.to; h++) for (const m of [0, 15, 30, 45]) slots.push(`${String(h).padStart(2, '0')}:${String(m).padStart(2, '0')}`);
    const seededBusy = (s) => { let x = 0; for (const ch of fac.id + ap.day + s) x = (x * 31 + ch.charCodeAt(0)) % 97; return x < 30; };
    const booked = (s) => db.appointments.some((a) => a.fac === fac.id && a.day === ap.day && a.slot === s);
    const last = db.cases[db.cases.length - 1];
    $('#appointments').innerHTML = `
      <div class="grid">
        <div class="card">
          <h2>Book a slot at the government hospital</h2>
          <p class="muted">Cheppu checks the facility's calendar for free time before it books. In the real build this is one Google Calendar per facility.</p>
          <label>Facility <select id="ap-fac">${D.facilities.map((f) => `<option value="${f.id}" ${f.id === fac.id ? 'selected' : ''}>${esc(f.name)} · ${esc(f.doctor)}</option>`).join('')}</select></label>
          <div class="days">${days.map((d) => { const open = fac.days.includes(d.getDay()); return `<button class="day ${iso(d) === ap.day ? 'on' : ''} ${open ? '' : 'off'}" data-day="${iso(d)}" ${open ? '' : 'disabled'}>${d.toLocaleDateString('en-IN', { weekday: 'short' })}<br>${d.getDate()}</button>`; }).join('')}</div>
          <div class="slots">${slots.map((s) => { const busy = seededBusy(s) || booked(s); return `<button class="slot ${busy ? 'busy' : ''} ${ap.slot === s ? 'pick' : ''}" data-slot="${s}" ${busy ? 'disabled' : ''}>${s}</button>`; }).join('')}</div>
          <h3>Patient</h3>
          <div class="say"><input id="ap-name" placeholder="Name" value="${esc(last?.name || '')}"><input id="ap-mobile" placeholder="Mobile" value="${esc(last?.mobile || '')}"></div>
          <p><button class="btn" id="ap-book" ${ap.slot ? '' : 'disabled'}>Book ${ap.slot ? esc(ap.slot) : 'a slot'}</button></p>
          <div id="ap-msg"></div>
        </div>
        <div class="card"><h2>Bookings</h2>
          ${db.appointments.length ? `<table><tr><th>When</th><th>Facility</th><th>Patient</th><th>Calendar</th></tr>${db.appointments.map((a) => `<tr><td>${esc(a.day)} ${esc(a.slot)}</td><td>${esc(D.facilities.find((f) => f.id === a.fac).name)}</td><td>${esc(a.name)}<br><span class="muted">${esc(a.mobile)}</span></td><td><span class="pill">event ${esc(a.eventId)}</span></td></tr>`).join('')}</table>` : '<p class="muted">No bookings yet.</p>'}
          <h3>Reminder (mock)</h3><p class="muted">The day before, Cheppu would send: "రేపు ${'{'}time{'}'}కి డాక్టర్‌ను కలవాలి" (See the doctor tomorrow at {time}).</p>
        </div>
      </div>`;
    $('#ap-fac').onchange = (e) => { ap = { fac: e.target.value, day: null, slot: null }; renderers.appointments(); };
    document.querySelectorAll('.day[data-day]').forEach((b) => b.onclick = () => { ap.day = b.dataset.day; ap.slot = null; renderers.appointments(); });
    document.querySelectorAll('.slot[data-slot]').forEach((b) => b.onclick = () => { ap.slot = b.dataset.slot; renderers.appointments(); });
    $('#ap-book').onclick = () => {
      const name = $('#ap-name').value.trim(), mobile = $('#ap-mobile').value.trim();
      if (!name || mobile.replace(/\D/g, '').length !== 10) { $('#ap-msg').innerHTML = '<p class="result-bad">Add a name and a 10-digit mobile.</p>'; return; }
      db.appointments = load().appointments; // another tab may have booked since this one loaded
      if (booked(ap.slot)) { $('#ap-msg').innerHTML = '<p class="result-bad">That slot was just taken. Pick another.</p>'; return; }
      const a = { fac: fac.id, day: ap.day, slot: ap.slot, name, mobile, eventId: Math.random().toString(36).slice(2, 8) };
      db.appointments.push(a); save(); const s = ap.slot; ap.slot = null; renderers.appointments();
      $('#ap-msg').innerHTML = `<p class="result-ok">Booked ${esc(a.day)} at ${esc(s)}. Free-time check passed, calendar event created (mock).</p>`;
      speak(`మీ అపాయింట్‌మెంట్ ${a.day} న ${s} కి బుక్ అయింది.`);
    };
  };

  // ======================================================
  // 3. Phone helpline (inbound, Sarvam voice RAG)
  // ======================================================
  const samples = [
    'ఇన్కమ్ సర్టిఫికేట్ కోసం ఏ పత్రాలు కావాలి, ఎక్కడ అప్‌లోడ్ చేయాలి?',
    'Where do I upload documents for a land record correction?',
    'పెన్షన్ కోసం ఎక్కడ అప్లై చేయాలి?',
    'నా ఫిర్యాదు ఏమైంది? CHP-2412-0421',
    'What happened to my complaint? Mobile 90000 00011',
    'మా వీధిలో నీళ్లు రావడం లేదు',
    'How do I get a ration card?',
  ];
  const QUESTION = /\?|what|which|how|where|documents|upload|apply|need|ఏ |ఏమి|ఎలా|ఎక్కడ|పత్రాలు|కావాలి|అప్లై|అప్‌లోడ్/i;
  const WHERE = /where|upload|apply|submit|ఎక్కడ|అప్‌లోడ్|అప్లై|ఇవ్వాలి/i;
  function retrieve(q) {
    const words = q.toLowerCase().split(/[\s?,.]+/).filter(Boolean);
    return D.kb.map((k) => ({ k, s: k.keywords.filter((w) => words.some((x) => x.includes(w.toLowerCase()) || (w.toLowerCase().includes(x) && x.length > 3))).length }))
      .sort((a, b) => b.s - a.s);
  }
  let hlLang = 'te-IN';
  renderers.helpline = () => {
    $('#helpline').innerHTML = `
      <div class="grid">
        <div class="card">
          <h2>Inbound call: ask, check status, or file</h2>
          <p class="muted">A citizen dials the Cheppu number and speaks. Each turn: speech to text → planner picks one of three paths → answer from the verified list or the case records → spoken reply.</p>
          <div class="phone"><div class="screen">
            <div class="num">📞 Cheppu helpline</div>
            <div class="muted" style="color:#9fc">Connected · <select id="hl-lang"><option value="te-IN" ${hlLang === 'te-IN' ? 'selected' : ''}>Telugu</option><option value="en-IN" ${hlLang === 'en-IN' ? 'selected' : ''}>English</option></select></div>
            <div id="hl-log" style="display:flex;flex-direction:column;gap:6px;flex:1;overflow:auto;max-height:260px"></div>
            <button class="btn" id="hl-mic">🎤 Hold the call: speak</button>
            <select id="hl-pick"><option value="">…or pick what the caller says</option>${samples.map((s) => `<option>${esc(s)}</option>`).join('')}</select>
            <input id="hl-q" placeholder="…or type it">
            <div style="display:flex;gap:6px"><button class="btn" id="hl-ask" style="flex:1">Send</button><button class="btn warn" id="hl-human">Talk to a person</button></div>
            <div id="hl-msg" class="muted" style="color:#fc9"></div>
          </div></div>
        </div>
        <div>
          <div class="card"><h2>What happens inside one turn</h2><div class="trace" id="hl-trace">Waiting for the caller…</div></div>
          <div class="card" style="margin-top:16px"><h2>Retrieved from the verified list</h2><div id="hl-ctx" class="muted">Nothing retrieved yet.</div></div>
          <div class="card" style="margin-top:16px"><h3>Cost of this call (estimate)</h3><p id="hl-cost" class="muted">–</p>
          <p class="muted">Prices: speech to text ₹0.49/min, bulbul:v4-flash ₹2 per 1,000 characters, sarvam-105b ₹10/₹25 per million tokens (Sarvam pricing, read 11 Dec 2026). Or Sarvam Voice Agents from about ₹3/min with everything included.</p></div>
        </div>
      </div>`;
    let secs = 0, chars = 0;
    const log = (who, t) => { const b = document.createElement('div'); b.className = `bub ${who}`; b.textContent = t; $('#hl-log').append(b); $('#hl-log').scrollTop = 1e9; return b; };
    const say = (t) => { const was = $('#speak').checked; $('#speak').checked = true; speak(t); $('#speak').checked = was; }; // a phone call always speaks
    $('#hl-lang').onchange = (e) => { hlLang = e.target.value; };
    $('#hl-pick').onchange = (e) => { $('#hl-q').value = e.target.value; };
    $('#hl-human').onclick = () => { log('', 'సరే, కార్యాలయ సిబ్బందికి కలుపుతున్నాను. (Transferring to the office during working hours — mock)'); $('#hl-trace').textContent += '\nhandoff → office desk (SIP transfer in the real build)'; };
    $('#hl-mic').onclick = () => { $('#hl-msg').textContent = ''; listen(hlLang, $('#hl-mic'), (t) => turn(t, 'mic'), (m) => { $('#hl-msg').textContent = m; }); };
    $('#hl-ask').onclick = () => { const q = $('#hl-q').value.trim(); if (q) { $('#hl-q').value = ''; $('#hl-pick').value = ''; turn(q, 'typed'); } };

    function turn(q, how) {
      log('c', q);
      const lang = /[ఀ-౿]/.test(q) ? 'te' : 'en', te = lang === 'te';
      const lines = [`1. STT  saaras:v4 → "${q}"  (lang=${lang}-IN${how === 'mic' ? ', from the microphone' : ''})`];
      let answer, route, kb = null, handOff = null;
      const wantsStatus = /status|happened|ఏమైంది|స్థితి|CHP-|complaint|ఫిర్యాదు/i.test(q) && /\d{4}/.test(q);
      const grievance = classify(q);
      if (wantsStatus) {
        route = 'status_check';
        const c = findCase(q);
        lines.push('2. PLAN route=status_check (reference or mobile number found)');
        if (c) {
          lines.push(`3. DB   case ${c.ref} → status=${c.status}, village=${c.village}`);
          answer = te ? `మీ ఫిర్యాదు ${c.ref} స్థితి: ${STATUS_TE[c.status]}.` : `Your complaint ${c.ref} is: ${STATUS[c.status]}.`;
        } else { lines.push('3. DB   no matching case'); answer = te ? 'ఆ నంబర్‌తో ఫిర్యాదు కనిపించలేదు. నంబర్ మళ్ళీ చెప్పండి.' : 'I could not find a complaint with that number. Please say it again.'; }
        $('#hl-ctx').textContent = 'Status comes from the case records, not the list.';
      } else if (grievance && !QUESTION.test(q)) {
        route = 'new_grievance'; handOff = grievance;
        lines.push(`2. PLAN route=new_grievance (classifier → ${grievance})`);
        lines.push('3. FLOW the same officer flow as the web: name, mobile, village, details, consent, read-back, "yes" saves');
        answer = te ? `సరే, మీ "${D.requestTypes[grievance].te}" ఫిర్యాదు ఇప్పుడే రాస్తాను.` : `Okay, I'll write your "${D.requestTypes[grievance].label}" complaint now.`;
        $('#hl-ctx').textContent = 'A new complaint goes to the officer flow; nothing is retrieved.';
      } else {
        const scored = retrieve(q), top = scored[0], where = WHERE.test(q);
        lines.push(`2. PLAN path=question → RAG (a question about a service${where ? ', asks where to apply or upload' : ''})`);
        lines.push(`3. RAG  top matches: ${scored.slice(0, 3).map((x) => `${x.k.id}(${x.s})`).join(', ')}`);
        if (top.s > 0) {
          route = 'rag_answer'; kb = top.k;
          lines.push(`4. LLM  sarvam-105b answers only from "${kb.title}": documents + where to apply/upload, names the office`);
          answer = te ? (where ? `${kb.where_te} ${kb.docs_te}` : `${kb.docs_te} ${kb.where_te}`) : (where ? `${kb.where_en} ${kb.docs_en}` : `${kb.docs_en} ${kb.where_en}`);
          $('#hl-ctx').innerHTML = `<div class="form"><b>${esc(kb.title)}</b> · ${esc(kb.office)}
            <p><b>Bring:</b> ${esc(kb.docs_en)}</p><p><b>Where to apply / upload:</b> ${esc(kb.where_en)}</p>
            <p><b>Uploaded:</b> ${kb.upload.map(esc).join(', ')}${kb.fee ? ` · <b>Fee:</b> ${esc(kb.fee)}` : ''}${kb.time ? ` · <b>Time:</b> ${esc(kb.time)}` : ''}</p>
            <p class="muted">Source: ${esc(kb.source)}. To be checked against the official page before a pilot.</p></div>`;
        } else {
          route = 'not_sure';
          lines.push('4. LLM  nothing in the verified list → safe fallback, no guessing');
          answer = te ? 'దీని గురించి నాకు ఖచ్చితంగా తెలియదు. దయచేసి గ్రామ పంచాయతీ కార్యాలయాన్ని అడగండి.' : "I'm not sure about that. Please ask the Gram Panchayat office.";
          $('#hl-ctx').textContent = 'No entry matched, so Cheppu does not guess.';
        }
      }
      lines.push(`5. TTS  bulbul:v4-flash speaks ${answer.length} characters`);
      lines.push(`6. LOG  call turn saved · route=${route}`);
      log('', answer); say(answer);
      if (handOff) {
        const b = document.createElement('button'); b.className = 'btn alt'; b.textContent = 'Continue filing this call →';
        b.onclick = () => { document.querySelector('#tabs [data-tab="citizen"]').click(); citizenStart('phone', q); };
        log('', '').replaceWith(b);
      }
      db.calls.push({ at: new Date().toISOString().slice(0, 10), route, kb: kb?.id, lang, village: '' }); save();
      $('#hl-trace').textContent = lines.join('\n');
      secs += 6; chars += answer.length;
      const cost = (secs / 60) * 0.49 + (chars / 1000) * 2 + 0.01;
      $('#hl-cost').textContent = `${secs}s of caller audio, ${chars} spoken characters ≈ ₹${cost.toFixed(2)} in Sarvam usage so far (my estimate, before telephony and GST).`;
    }
  };

  // ======================================================
  // 4. Village calls (outbound)
  // ======================================================
  const templates = {
    gram_sabha: { label: 'Gram sabha meeting', te: 'మీ గ్రామంలో గ్రామ సభ ఆదివారం ఉదయం 10 గంటలకు జరుగుతుంది.' },
    health_camp: { label: 'Health camp', te: 'మీ గ్రామంలో ఉచిత ఆరోగ్య శిబిరం శనివారం జరుగుతుంది.' },
    pension_date: { label: 'Pension date', te: 'ఈ నెల పెన్షన్ పంపిణీ 5వ తేదీన జరుగుతుంది.' },
  };
  function contacts() {
    const map = new Map();
    db.cases.forEach((c) => map.set(c.mobile, { name: c.name, mobile: c.mobile, village: c.village, consent: c.consent }));
    db.contacts.forEach((c) => { if (!map.has(c.mobile)) map.set(c.mobile, c); });
    return [...map.values()];
  }
  let vg = { village: D.villages[0], tpl: 'gram_sabha' };
  renderers.village = () => {
    const all = contacts().filter((c) => c.village === vg.village);
    const ok = all.filter((c) => c.consent);
    $('#village').innerHTML = `
      <div class="grid">
        <div class="card">
          <h2>Call every consented number in a village</h2>
          <p class="muted">Numbers come from modules 1–3, only where the citizen said yes. Saying "stop" on a call removes the number.</p>
          <p><label>Village <select id="vg-v">${D.villages.map((v) => `<option ${v === vg.village ? 'selected' : ''}>${v}</option>`).join('')}</select></label>
          <label>Message <select id="vg-t">${Object.entries(templates).map(([k, t]) => `<option value="${k}" ${k === vg.tpl ? 'selected' : ''}>${t.label}</option>`).join('')}</select></label></p>
          <div class="form"><b>Officer says:</b> ${esc(templates[vg.tpl].te)}</div>
          <table style="margin-top:10px"><tr><th>Name</th><th>Mobile</th><th>Consent</th></tr>${all.map((c) => `<tr><td>${esc(c.name)}</td><td>${esc(c.mobile)}</td><td>${c.consent ? '<span class="pill resolved">yes</span>' : '<span class="pill filed">no – skipped</span>'}</td></tr>`).join('') || '<tr><td colspan="3" class="muted">No contacts in this village yet.</td></tr>'}</table>
          <p><button class="btn" id="vg-run" ${ok.length ? '' : 'disabled'}>Run simulated campaign to ${ok.length} number${ok.length === 1 ? '' : 's'}</button></p>
          <p class="muted">No real calls. In the real build this is a Sarvam Voice Agents campaign with one cohort per village, after consent and TRAI checks.</p>
        </div>
        <div class="card"><h2>Campaign results</h2><div id="vg-res">${db.campaigns.slice().reverse().map(campaignHtml).join('') || '<p class="muted">No campaigns run yet.</p>'}</div></div>
      </div>`;
    $('#vg-v').onchange = (e) => { vg.village = e.target.value; renderers.village(); };
    $('#vg-t').onchange = (e) => { vg.tpl = e.target.value; renderers.village(); };
    $('#vg-run').onclick = () => {
      const outcomes = ['answered', 'answered', 'no_answer', 'answered', 'said_stop'];
      const res = ok.map((c, i) => ({ name: c.name, mobile: c.mobile, outcome: outcomes[(i + db.campaigns.length) % outcomes.length] }));
      res.filter((r) => r.outcome === 'said_stop').forEach((r) => {
        db.cases.forEach((c) => { if (c.mobile === r.mobile) c.consent = false; });
        db.contacts.forEach((c) => { if (c.mobile === r.mobile) c.consent = false; });
      });
      db.campaigns.push({ village: vg.village, tpl: vg.tpl, at: new Date().toLocaleString('en-IN'), res }); save(); renderers.village();
    };
  };
  function campaignHtml(c) {
    const n = (o) => c.res.filter((r) => r.outcome === o).length;
    return `<div class="form" style="margin-bottom:8px"><b>${esc(templates[c.tpl].label)} · ${esc(c.village)}</b> <span class="muted">${esc(c.at)}</span>
      <p>${n('answered')} answered · ${n('no_answer')} no answer (retry later) · ${n('said_stop')} said "stop" (removed)</p>
      ${c.res.map((r) => `<div class="muted">${esc(r.name)} ${esc(r.mobile)} → ${r.outcome.replace('_', ' ')}</div>`).join('')}</div>`;
  }

  // ======================================================
  // 5. Office dashboard
  // ======================================================
  let of = { village: '' };
  renderers.office = () => {
    const cs = db.cases.filter((c) => !of.village || c.village === of.village).slice().reverse();
    const count = (s) => db.cases.filter((c) => c.status === s).length;
    $('#office').innerHTML = `
      <div class="kpis">${Object.keys(STATUS).map((s) => `<div class="kpi"><b>${count(s)}</b>${STATUS[s]}</div>`).join('')}</div>
      ${analyticsHtml()}
      <div class="card">
        <h2>Panchayat / Mee Seva desk</h2>
        <p class="muted">Change a status here, then ask the phone helpline "what happened to my complaint?" with that reference: the citizen hears the new status.</p>
        <p><label>Village <select id="of-v"><option value="">All</option>${D.villages.map((v) => `<option ${v === of.village ? 'selected' : ''}>${v}</option>`).join('')}</select></label></p>
        <table><tr><th>Reference</th><th>Request</th><th>Citizen</th><th>Came by</th><th>Status</th><th>Letter</th></tr>
        ${cs.map((c) => `<tr><td><b>${esc(c.ref)}</b><br><span class="muted">${esc(c.created)}</span></td><td>${esc(D.requestTypes[c.type].label)}<br><span class="muted">${esc(D.requestTypes[c.type].office)}</span></td>
          <td>${esc(c.name)}<br><span class="muted">${esc(c.mobile)} · ${esc(c.village)}</span></td><td>${esc(c.channel)}${(c.outputs || []).length ? `<br><span class="muted">sent: ${esc(c.outputs.join(', '))}</span>` : ''}</td>
          <td><select data-ref="${esc(c.ref)}">${Object.entries(STATUS).map(([k, v]) => `<option value="${k}" ${k === c.status ? 'selected' : ''}>${v}</option>`).join('')}</select> <span class="pill ${c.status}">${STATUS[c.status]}</span></td>
          <td><button class="btn alt" data-letter="${esc(c.ref)}">View</button></td></tr>`).join('')}</table>
      </div>`;
    $('#of-v').onchange = (e) => { of.village = e.target.value; renderers.office(); };
    document.querySelectorAll('select[data-ref]').forEach((s) => s.onchange = () => { db.cases.find((c) => c.ref === s.dataset.ref).status = s.value; save(); renderers.office(); });
    document.querySelectorAll('button[data-letter]').forEach((b) => b.onclick = () => openLetter(db.cases.find((c) => c.ref === b.dataset.letter)));
  };

  // User analytics for the office: who Cheppu served, for what, from where and by which channel.
  const ROUTE = { rag_answer: 'Document / where-to-apply question', status_check: 'Status check', new_grievance: 'New complaint by phone', not_sure: 'Not in the list (sent to office)' };
  const CHANNEL = { web: 'Web officer', phone: 'Phone line', whatsapp: 'WhatsApp' };
  function tally(list, key) { const m = {}; list.forEach((x) => { const k = key(x); if (k) m[k] = (m[k] || 0) + 1; }); return Object.entries(m).sort((a, b) => b[1] - a[1]); }
  function bars(title, rows) {
    const max = Math.max(1, ...rows.map(([, n]) => n));
    return `<div class="card"><h3>${esc(title)}</h3>${rows.length ? rows.map(([k, n]) => `<div class="bar"><span>${esc(k)}</span><i style="width:${Math.round((n / max) * 100)}%"></i><b>${n}</b></div>`).join('') : '<p class="muted">No data yet.</p>'}</div>`;
  }
  function analyticsHtml() {
    const cs = db.cases, calls = db.calls;
    const people = new Set([...cs.map((c) => c.mobile.replace(/\D/g, '')), ...db.contacts.map((c) => c.mobile.replace(/\D/g, ''))]);
    const consent = contacts().filter((c) => c.consent).length;
    const open = cs.filter((c) => c.status !== 'resolved');
    const today = new Date();
    const age = open.length ? Math.round(open.reduce((n, c) => n + (today - new Date(c.created)) / 864e5, 0) / open.length) : 0;
    const kbTitle = (id) => D.kb.find((k) => k.id === id)?.title;
    return `<h2 class="sec">User analytics</h2>
      <div class="kpis">
        <div class="kpi"><b>${people.size}</b>Citizens reached</div>
        <div class="kpi"><b>${cs.length}</b>Cases filed</div>
        <div class="kpi"><b>${calls.length}</b>Helpline calls</div>
        <div class="kpi"><b>${db.appointments.length}</b>Hospital bookings</div>
        <div class="kpi"><b>${people.size ? Math.round((consent / contacts().length) * 100) : 0}%</b>Said yes to calls</div>
        <div class="kpi"><b>${age} d</b>Average age of open cases</div>
      </div>
      <div class="grid3">
        ${bars('Cases by service', tally(cs, (c) => D.requestTypes[c.type].label))}
        ${bars('Cases by village', tally(cs, (c) => c.village))}
        ${bars('Cases by channel', tally(cs, (c) => CHANNEL[c.channel] || c.channel))}
        ${bars('Helpline calls by path', tally(calls, (c) => ROUTE[c.route]))}
        ${bars('What callers asked about', tally(calls.filter((c) => c.kb), (c) => kbTitle(c.kb)))}
        ${bars('Call language', tally(calls, (c) => (c.lang === 'te' ? 'Telugu' : 'English')))}
      </div>
      <p class="muted">Counts come from the demo's saved cases, calls and bookings. In the real build these are queries on the Case, Call log and Appointment tables.</p>`;
  }

  // ======================================================
  // Roadmap
  // ======================================================
  renderers.roadmap = () => {
    $('#roadmap').innerHTML = `
      <div class="grid">
        <div class="card"><h2>Build phases</h2>${D.phases.map(([p, t, d]) => `<div class="phase"><div class="tag">${esc(p)}</div><div><b>${esc(t)}</b><div class="muted">${esc(d)}</div></div></div>`).join('')}</div>
        <div class="card"><h2>Sarvam voice stack</h2>
          <table>
            <tr><th>Job</th><th>Model</th><th>Price (11 Dec 2026)</th></tr>
            <tr><td>Hear</td><td>saaras:v4</td><td>₹0.49 / min</td></tr>
            <tr><td>Think</td><td>sarvam-105b</td><td>₹10 in / ₹25 out per 1M tokens</td></tr>
            <tr><td>Speak</td><td>bulbul:v4-flash</td><td>₹2 / 1,000 chars</td></tr>
            <tr><td>Phone line + campaigns</td><td>Sarvam Voice Agents</td><td>from ~₹3 / min</td></tr>
          </table>
          <h3>One engine, four doors</h3>
          <p class="muted">The same LangGraph planner and case records serve the web officer, WhatsApp, the inbound helpline and the village calls, so a fix in one place fixes all four.</p>
        </div>
      </div>`;
  };

  citizenStart();
  Object.entries(renderers).forEach(([, r]) => r());
})();
