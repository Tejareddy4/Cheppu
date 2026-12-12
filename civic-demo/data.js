// Mock data for the civic services demo. Nothing here is real or verified.
window.DEMO = {
  villages: ['Ramapuram', 'Seetharampuram', 'Kondapur', 'Mokila'],

  requestTypes: {
    pension_stopped: {
      label: 'Pension stopped', te: 'పెన్షన్ ఆగిపోయింది', office: 'Mandal Parishad Development Officer (MPDO)',
      submit: { en: 'Hand it in at Prajavani in the Mandal Parishad office (Mondays, 10 am to 1 pm); the office registers it on the Prajavani portal.', te: 'మండల పరిషత్ కార్యాలయంలో ప్రజావాణిలో ఇవ్వండి (సోమవారం ఉదయం 10 నుండి 1 వరకు). కార్యాలయం దాన్ని ప్రజావాణి పోర్టల్‌లో నమోదు చేస్తుంది.' },
      keywords: ['pension', 'పెన్షన్', 'old age', 'grandmother', 'అమ్మమ్మ', 'నానమ్మ'],
      fields: [
        { key: 'beneficiary', q: 'పెన్షన్ ఎవరి పేరు మీద ఉంది?', en: 'Whose name is the pension in?', sample: ['Lakshmamma', 'Venkatamma'] },
        { key: 'months', q: 'ఎన్ని నెలలుగా రావడం లేదు?', en: 'For how many months has it not come?', sample: ['3 months', '2 months'] },
      ],
    },
    water_or_streetlight_complaint: {
      label: 'No water / streetlight', te: 'నీళ్లు రావడం లేదు / వీధి దీపం', office: 'Gram Panchayat Secretary',
      submit: { en: 'Give it to the Gram Panchayat Secretary; if nothing happens, take it to Prajavani at the Mandal Parishad office on a Monday.', te: 'గ్రామ పంచాయతీ కార్యదర్శికి ఇవ్వండి. పని కాకపోతే సోమవారం మండల పరిషత్ ప్రజావాణికి తీసుకెళ్లండి.' },
      keywords: ['water', 'నీళ్లు', 'నీరు', 'tap', 'light', 'streetlight', 'దీపం'],
      fields: [
        { key: 'issue', q: 'సమస్య నీళ్లా, వీధి దీపమా?', en: 'Is it water or a streetlight?', sample: ['Water', 'Streetlight'] },
        { key: 'days', q: 'ఎన్ని రోజులుగా ఈ సమస్య ఉంది?', en: 'How many days has this been going on?', sample: ['5 days', '2 weeks'] },
      ],
    },
    land_record_correction: {
      label: 'Land record correction', te: 'భూమి రికార్డు సవరణ', office: 'Tahsildar office',
      submit: { en: 'Apply on the Bhu Bharati portal (a Mee Seva operator can do it for you); the Tahsildar or RDO decides, and appeals go to the Collector.', te: 'భూ భారతి పోర్టల్‌లో దరఖాస్తు చేయండి (మీ సేవ కేంద్రంలో చేయించుకోవచ్చు). తహసీల్దార్ లేదా ఆర్డీఓ నిర్ణయిస్తారు.' },
      keywords: ['land', 'భూమి', 'record', 'patta', 'పట్టా', 'survey'],
      fields: [
        { key: 'survey', q: 'సర్వే నంబర్ చెప్పండి.', en: 'Tell me the survey number.', sample: ['112/A', '45'] },
        { key: 'mistake', q: 'రికార్డులో తప్పు ఏమిటి?', en: 'What is wrong in the record?', sample: ['Name spelled wrong', 'Area is less'] },
      ],
    },
  },

  // Knowledge base for the helpline RAG: what to bring, where to apply and what gets uploaded.
  // Filled from public guides and news reports read on 11 Dec 2026, not yet checked against official department pages.
  kb: [
    { id: 'kb-income', title: 'Income certificate', office: 'Mee Seva centre; MRO (Tahsildar) approves',
      keywords: ['income', 'ఆదాయ', 'ఇన్కమ్'],
      docs_te: 'ఆధార్, రేషన్ కార్డు, ఆదాయ స్వీయ ప్రకటన, ఫోటో తీసుకెళ్లండి.',
      docs_en: 'Bring Aadhaar, ration card, an income self-declaration and a photo.',
      where_te: 'ఏ మీ సేవ కేంద్రంలోనైనా అప్లై చేయండి; ఆపరేటర్ మీ పత్రాలను స్కాన్ చేసి మీ సేవ పోర్టల్‌లో అప్‌లోడ్ చేస్తారు. ఎమ్మార్వో ఆమోదిస్తారు.',
      where_en: 'Apply at any Mee Seva centre or on the Telangana Mee Seva site; the documents are scanned and uploaded there, and the MRO approves.',
      upload: ['Aadhaar', 'Ration card', 'Self-declaration of income', 'Photo'], fee: '₹80 Mee Seva charge (revised 1 Apr 2026)', time: '7 to 30 days',
      source: 'Fee: Deccan Chronicle and NewsMeter, 1 Apr 2026; steps: CitizenNest guide (third-party)' },
    { id: 'kb-caste', title: 'Caste certificate', office: 'Mee Seva centre; MRO (Tahsildar) approves',
      keywords: ['caste', 'కుల', 'community'],
      docs_te: 'ఆధార్, తల్లిదండ్రుల కుల పత్రం, పాఠశాల రికార్డు తీసుకెళ్లండి.',
      docs_en: "Bring Aadhaar, a parent's caste certificate and a school record.",
      where_te: 'మీ సేవ కేంద్రంలో అప్లై చేయండి; పత్రాలు అక్కడే అప్‌లోడ్ అవుతాయి.',
      where_en: 'Apply at a Mee Seva centre; the documents are uploaded there.',
      upload: ['Aadhaar', "Parent's caste certificate", 'School record'], source: 'sample entry, to check' },
    { id: 'kb-pension', title: 'Old-age pension', office: 'MRO office (Tahsildar)',
      keywords: ['pension', 'పెన్షన్', 'old', 'age', 'aasara', 'cheyutha'],
      docs_te: 'ఆధార్, వయసు ధ్రువీకరణ, బ్యాంక్ పాస్‌బుక్, ఫోటో తీసుకెళ్లండి.',
      docs_en: 'Bring Aadhaar, proof of age, bank passbook and a photo.',
      where_te: 'ఎమ్మార్వో కార్యాలయంలో అప్లై చేయండి. పెన్షన్ ఆగిపోతే సోమవారం మండల ప్రజావాణిలో ఫిర్యాదు చేయండి.',
      where_en: 'Apply at the MRO office. If a pension has stopped, complain at Prajavani in the Mandal Parishad office on a Monday.',
      upload: ['Aadhaar', 'Proof of age', 'Bank passbook', 'Photo'], source: 'Nalgonda district site (official): apply at MRO offices; documents still to check; Prajavani timing from The Pioneer, 5 Aug 2026' },
    { id: 'kb-land', title: 'Land record correction', office: 'Tahsildar or RDO',
      keywords: ['land', 'భూమి', 'record', 'patta', 'పట్టా', 'survey', 'bhu', 'bharati', 'dharani'],
      docs_te: 'పట్టా పాస్‌బుక్, సర్వే నంబర్, తప్పు చూపించే పత్రం, ఆధార్ తీసుకెళ్లండి.',
      docs_en: 'Bring the pattadar passbook, the survey number, a paper that shows the mistake, and Aadhaar.',
      where_te: 'భూ భారతి పోర్టల్‌లో దరఖాస్తు చేసి పత్రాలు అప్‌లోడ్ చేయండి; మీ సేవలో చేయించుకోవచ్చు. తహసీల్దార్ లేదా ఆర్డీఓ నిర్ణయిస్తారు.',
      where_en: 'Apply and upload the papers on the Bhu Bharati portal (a Mee Seva operator can help); the Tahsildar or RDO decides, and appeals go to the Collector.',
      upload: ['Pattadar passbook', 'Proof of the mistake', 'Aadhaar'], source: 'The News Minute on Bhu Bharati' },
    { id: 'kb-birth', title: 'Birth certificate', office: 'Gram Panchayat secretary (registrar)',
      keywords: ['birth', 'జనన', 'baby', 'child'],
      docs_te: 'ఆసుపత్రి డిశ్చార్జ్ పత్రం, తల్లిదండ్రుల ఆధార్ తీసుకెళ్లండి.',
      docs_en: "Bring the hospital discharge slip and the parents' Aadhaar.",
      where_te: 'గ్రామంలో అయితే గ్రామ పంచాయతీ కార్యదర్శి దగ్గర నమోదు చేయండి.',
      where_en: 'In a village, register it with the Gram Panchayat secretary.',
      upload: ['Hospital discharge slip', "Parents' Aadhaar"], source: 'sample entry, to check' },
    { id: 'kb-grievance', title: 'Any complaint (Prajavani)', office: 'Mandal Parishad office',
      keywords: ['complaint', 'ఫిర్యాదు', 'prajavani', 'ప్రజావాణి', 'grievance', 'water', 'నీళ్లు', 'నీరు'],
      docs_te: 'మీ ఫిర్యాదు రాసిన లేఖ, ఆధార్ కాపీ తీసుకెళ్లండి. చెప్పు లేఖ రాసి ఇస్తుంది.',
      docs_en: 'Bring the written complaint and a copy of Aadhaar. Cheppu can write the letter for you.',
      where_te: 'సోమవారం ఉదయం 10 నుండి 1 వరకు మండల పరిషత్ కార్యాలయంలో ప్రజావాణిలో ఇవ్వండి; అక్కడ ప్రజావాణి పోర్టల్‌లో నమోదు చేస్తారు.',
      where_en: 'Hand it in at Prajavani in the Mandal Parishad office, Mondays 10 am to 1 pm; they register it on the Prajavani portal.',
      upload: ['Complaint letter', 'Aadhaar copy'], source: 'The Pioneer, 5 Aug 2026' },
  ],

  // Helpline calls already logged, so the dashboard has history on first load.
  seedCalls: [
    { at: '2026-12-08', route: 'rag_answer', kb: 'kb-income', lang: 'te', village: 'Ramapuram' },
    { at: '2026-12-08', route: 'rag_answer', kb: 'kb-pension', lang: 'te', village: 'Ramapuram' },
    { at: '2026-12-09', route: 'status_check', lang: 'te', village: 'Seetharampuram' },
    { at: '2026-12-09', route: 'rag_answer', kb: 'kb-land', lang: 'te', village: 'Kondapur' },
    { at: '2026-12-10', route: 'new_grievance', lang: 'te', village: 'Seetharampuram' },
    { at: '2026-12-10', route: 'rag_answer', kb: 'kb-income', lang: 'en', village: 'Mokila' },
    { at: '2026-12-10', route: 'not_sure', lang: 'te', village: 'Mokila' },
  ],

  facilities: [
    { id: 'phc-shankarpally', name: 'PHC Shankarpally (sample)', doctor: 'Medical Officer', days: [1, 2, 3, 4, 5, 6], from: 9, to: 13 },
    { id: 'sc-ramapuram', name: 'Sub-centre Ramapuram (sample)', doctor: 'ANM nurse', days: [2, 4], from: 10, to: 12 },
  ],

  seedCases: [
    { ref: 'CHP-2412-0418', type: 'pension_stopped', name: 'Ramulu', mobile: '90000 00011', village: 'Ramapuram', fields: { beneficiary: 'Lakshmamma', months: '3 months' }, status: 'seen', channel: 'web', consent: true, created: '2026-12-08' },
    { ref: 'CHP-2412-0421', type: 'water_or_streetlight_complaint', name: 'Saritha', mobile: '90000 00012', village: 'Seetharampuram', fields: { issue: 'Water', days: '5 days' }, status: 'in_progress', channel: 'phone', consent: true, created: '2026-12-09' },
    { ref: 'CHP-2412-0425', type: 'land_record_correction', name: 'Narsimha', mobile: '90000 00013', village: 'Kondapur', fields: { survey: '112/A', mistake: 'Name spelled wrong' }, status: 'filed', channel: 'web', consent: false, created: '2026-12-10' },
    { ref: 'CHP-2412-0427', type: 'water_or_streetlight_complaint', name: 'Yadamma', mobile: '90000 00014', village: 'Ramapuram', fields: { issue: 'Streetlight', days: '2 weeks' }, status: 'resolved', channel: 'whatsapp', consent: true, created: '2026-12-10' },
  ],

  extraContacts: [
    { name: 'Mallesh', mobile: '90000 00021', village: 'Ramapuram', consent: true },
    { name: 'Padma', mobile: '90000 00022', village: 'Ramapuram', consent: true },
    { name: 'Srinu', mobile: '90000 00023', village: 'Seetharampuram', consent: true },
    { name: 'Kavitha', mobile: '90000 00024', village: 'Mokila', consent: false },
    { name: 'Raju', mobile: '90000 00025', village: 'Kondapur', consent: true },
  ],

  phases: [
    ['Phase 0', 'Finale, 13 Dec', 'Reference number and status, voice status check, WhatsApp share, one hospital booking.'],
    ['Phase 1', 'Backend and office dashboard', 'Postgres records, consent flags, office changes status, citizen hears it.'],
    ['Phase 2', 'Voice RAG in the app', 'Verified service list with sources; sarvam-105b answers in the citizen\'s language.'],
    ['Phase 3', 'WhatsApp and appointments', 'Business API templates, one calendar per facility, reminder the day before.'],
    ['Phase 4', 'Phone helpline (inbound)', 'Sarvam Voice Agents number; tools call Cheppu\'s backend and RAG; human handoff.'],
    ['Phase 5', 'Village calls (outbound)', 'Campaigns per village to consented numbers only, with "stop" to opt out.'],
    ['Phase 6', 'Portal and pilot', 'Upload through a department or Mee Seva operator; follow-up letters; one mandal pilot.'],
  ],
};
