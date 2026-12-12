export const WHATSAPP_TEMPLATES = [
  {
    id: 'welcome', title: 'Welcome', variants: {
      'en-IN': '*Cheppu · Welcome*\n\nHello. How can we help with your office request?\n- Tell us which service you need.\n- Send your question as text or a voice note.\n\n_Please do not send OTPs, passwords or bank details._',
      'te-IN': '*చెప్పు · స్వాగతం*\n\nనమస్కారం. మీ కార్యాలయ పనిలో ఏ సహాయం కావాలి?\n- మీకు ఏ సేవ కావాలో చెప్పండి.\n- మీ ప్రశ్నను రాసి లేదా వాయిస్ నోట్‌గా పంపండి.\n\n_దయచేసి OTPలు, పాస్‌వర్డ్‌లు లేదా బ్యాంకు వివరాలు పంపవద్దు._',
      'hi-IN': '*Cheppu · स्वागत है*\n\nनमस्ते। आपके कार्यालय के काम में हम क्या सहायता कर सकते हैं?\n- बताइए आपको कौन सी सेवा चाहिए।\n- अपना सवाल लिखकर या वॉइस नोट में भेजिए।\n\n_कृपया OTP, पासवर्ड या बैंक की जानकारी न भेजें।_',
    },
  },
  {
    id: 'request-details', title: 'Request details', variants: {
      'en-IN': '*Cheppu · Request details*\n\nPlease tell us:\n- The service you need\n- A short description of your question\n- Your village or area\n\n_Only share what is needed for this request. Do not send Aadhaar or bank details here._',
      'te-IN': '*చెప్పు · అభ్యర్థన వివరాలు*\n\nదయచేసి ఈ వివరాలు చెప్పండి:\n- మీకు కావలసిన సేవ\n- మీ ప్రశ్న గురించి సంక్షిప్తంగా\n- మీ గ్రామం లేదా ప్రాంతం\n\n_ఈ అభ్యర్థనకు అవసరమైన వివరాలు మాత్రమే పంపండి. ఆధార్ లేదా బ్యాంకు వివరాలు ఇక్కడ పంపవద్దు._',
      'hi-IN': '*Cheppu · अनुरोध का विवरण*\n\nकृपया बताइए:\n- आपको कौन सी सेवा चाहिए\n- आपके सवाल का संक्षिप्त विवरण\n- आपका गाँव या क्षेत्र\n\n_इस अनुरोध के लिए ज़रूरी जानकारी ही साझा करें। यहाँ आधार या बैंक की जानकारी न भेजें।_',
    },
  },
  {
    id: 'status-check', title: 'Status check', variants: {
      'en-IN': '*Cheppu · Status check*\n\nPlease send your Cheppu reference number, beginning with CH-, and tell us what you would like to check.\n\n_The office decides the status of your request. A reference number alone does not confirm approval._',
      'te-IN': '*చెప్పు · అభ్యర్థన స్థితి*\n\nCH-తో మొదలయ్యే మీ చెప్పు రిఫరెన్స్ నంబరు పంపి, ఏ విషయం తెలుసుకోవాలనుకుంటున్నారో చెప్పండి.\n\n_మీ అభ్యర్థనపై కార్యాలయం నిర్ణయం తీసుకుంటుంది. రిఫరెన్స్ నంబరు ఉన్నంత మాత్రాన ఆమోదం లభించినట్లు కాదు._',
      'hi-IN': '*Cheppu · अनुरोध की स्थिति*\n\nकृपया CH- से शुरू होने वाला अपना Cheppu रेफरेंस नंबर भेजें और बताइए आप क्या जाँचना चाहते हैं।\n\n_आपके अनुरोध पर निर्णय कार्यालय लेता है। केवल रेफरेंस नंबर होने का मतलब स्वीकृति मिलना नहीं है।_',
    },
  },
  {
    id: 'office-guidance', title: 'Office guidance', variants: {
      'en-IN': '*Cheppu · Office guidance*\n\nThis question needs confirmation from the office.\n- Tell us which detail is unclear.\n- Keep your request reference ready, if you have one.\n\n_Please confirm official requirements with the office before taking the next step._',
      'te-IN': '*చెప్పు · కార్యాలయ సూచన*\n\nఈ ప్రశ్నకు కార్యాలయం నుంచి నిర్ధారణ అవసరం.\n- ఏ వివరం స్పష్టంగా లేదో చెప్పండి.\n- మీ అభ్యర్థన రిఫరెన్స్ నంబరు ఉంటే సిద్ధంగా ఉంచుకోండి.\n\n_తదుపరి చర్యకు ముందు అధికారిక అవసరాలను కార్యాలయంలో నిర్ధారించుకోండి._',
      'hi-IN': '*Cheppu · कार्यालय से मार्गदर्शन*\n\nइस सवाल के लिए कार्यालय से पुष्टि ज़रूरी है।\n- बताइए कौन सी जानकारी स्पष्ट नहीं है।\n- आपके पास अनुरोध का रेफरेंस नंबर हो तो उसे तैयार रखें।\n\n_अगला कदम उठाने से पहले कार्यालय से आधिकारिक आवश्यकताओं की पुष्टि करें।_',
    },
  },
];

function inline(text) {
  const tokens = [];
  const marks = /(?<![\p{L}\p{N}_])([*_])(?=\S)([^*_\n]*?\S)\1(?![\p{L}\p{N}_])/gu;
  let cursor = 0;
  for (const match of text.matchAll(marks)) {
    if (match.index > cursor) tokens.push({ type: 'text', text: text.slice(cursor, match.index) });
    tokens.push({ type: match[1] === '*' ? 'bold' : 'italic', text: match[2] });
    cursor = match.index + match[0].length;
  }
  if (cursor < text.length) tokens.push({ type: 'text', text: text.slice(cursor) });
  return tokens;
}

// Preview a small WhatsApp subset; unsupported markup stays readable as literal text.
export function parseWhatsAppText(text = '') {
  return text.replace(/\r\n?/g, '\n').split('\n').map((line) => {
    const item = line.match(/^\s*(?:(-) |(\d{1,6})\. )(.*)$/);
    return { type: item ? (item[1] ? 'bullet' : 'number') : 'line',
      ...(item?.[2] ? { number: Number(item[2]) } : {}), tokens: inline(item ? item[3] : line) };
  });
}

export function formatSelection(text, start, end, style) {
  start = Math.max(0, Math.min(start, text.length));
  end = Math.max(start, Math.min(end, text.length));
  if (style === 'list') {
    const from = start === 0 ? 0 : text.lastIndexOf('\n', start - 1) + 1;
    const next = text.indexOf('\n', end > start && text[end - 1] === '\n' ? end - 1 : end);
    const to = next < 0 ? text.length : next;
    const selected = text.slice(from, to).split('\n').map((line) => line.startsWith('- ') ? line : `- ${line}`).join('\n');
    return { text: text.slice(0, from) + selected + text.slice(to), start: from, end: from + selected.length };
  }
  const mark = style === 'bold' ? '*' : style === 'italic' ? '_' : '';
  return { text: text.slice(0, start) + mark + text.slice(start, end) + mark + text.slice(end),
    start: start + mark.length, end: end + mark.length };
}
