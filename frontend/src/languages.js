export const LANGS = [
  { code: 'te-IN', name: 'తెలుగు', en: 'Telugu' },
  { code: 'hi-IN', name: 'हिन्दी', en: 'Hindi' },
  { code: 'en-IN', name: 'English', en: 'English' },
  { code: 'ta-IN', name: 'தமிழ்', en: 'Tamil' },
  { code: 'kn-IN', name: 'ಕನ್ನಡ', en: 'Kannada' },
  { code: 'ml-IN', name: 'മലയാളം', en: 'Malayalam' },
  { code: 'mr-IN', name: 'मराठी', en: 'Marathi' },
  { code: 'gu-IN', name: 'ગુજરાતી', en: 'Gujarati' },
  { code: 'bn-IN', name: 'বাংলা', en: 'Bengali' },
  { code: 'od-IN', name: 'ଓଡ଼ିଆ', en: 'Odia' },
  { code: 'pa-IN', name: 'ਪੰਜਾਬੀ', en: 'Punjabi' },
];

export const DEFAULT_LANG = 'te-IN';

const EN = {
  listening: 'Listening', thinking: 'Thinking', speaking: 'Speaking', paused: 'Paused',
  tapMic: 'Tap the mic', start: 'Start', download: 'Download', print: 'Print', share: 'Share',
  deleteData: 'Delete my data', conversation: 'Conversation', downloadChat: 'Download conversation',
};

const K = ['listening', 'thinking', 'speaking', 'paused', 'tapMic', 'start', 'download', 'print', 'share', 'deleteData', 'conversation', 'downloadChat'];
const row = (...v) => Object.fromEntries(K.map((k, i) => [k, v[i]]));

export const STATUS = {
  'te-IN': row('వింటున్నాను', 'ఆలోచిస్తున్నాను', 'మాట్లాడుతున్నాను', 'ఆపబడింది', 'మైక్ నొక్కండి', 'మొదలు పెట్టండి', 'డౌన్‌లోడ్', 'ప్రింట్', 'షేర్', 'నా డేటా తొలగించండి', 'సంభాషణ', 'సంభాషణ డౌన్‌లోడ్'),
  'hi-IN': row('सुन रहा हूँ', 'सोच रहा हूँ', 'बोल रहा हूँ', 'रुका हुआ', 'माइक दबाएँ', 'शुरू करें', 'डाउनलोड', 'प्रिंट', 'शेयर', 'मेरा डेटा हटाएँ', 'बातचीत', 'बातचीत डाउनलोड करें'),
  'en-IN': EN,
  'ta-IN': row('கேட்கிறேன்', 'யோசிக்கிறேன்', 'பேசுகிறேன்', 'இடைநிறுத்தப்பட்டது', 'மைக்கை அழுத்தவும்', 'தொடங்கு', 'பதிவிறக்கம்', 'அச்சிடு', 'பகிர்', 'என் தரவை நீக்கு', 'உரையாடல்', 'உரையாடலைப் பதிவிறக்கு'),
  'kn-IN': row('ಕೇಳುತ್ತಿದ್ದೇನೆ', 'ಯೋಚಿಸುತ್ತಿದ್ದೇನೆ', 'ಮಾತನಾಡುತ್ತಿದ್ದೇನೆ', 'ವಿರಾಮಗೊಂಡಿದೆ', 'ಮೈಕ್ ಒತ್ತಿ', 'ಪ್ರಾರಂಭಿಸಿ', 'ಡೌನ್‌ಲೋಡ್', 'ಪ್ರಿಂಟ್', 'ಹಂಚಿಕೊಳ್ಳಿ', 'ನನ್ನ ಡೇಟಾ ಅಳಿಸಿ', 'ಸಂಭಾಷಣೆ', 'ಸಂಭಾಷಣೆ ಡೌನ್‌ಲೋಡ್'),
  'ml-IN': row('കേൾക്കുന്നു', 'ആലോചിക്കുന്നു', 'സംസാരിക്കുന്നു', 'താൽക്കാലികമായി നിർത്തി', 'മൈക്ക് അമർത്തുക', 'തുടങ്ങുക', 'ഡൗൺലോഡ്', 'പ്രിന്റ്', 'പങ്കിടുക', 'എന്റെ ഡാറ്റ ഇല്ലാതാക്കുക', 'സംഭാഷണം', 'സംഭാഷണം ഡൗൺലോഡ്'),
  'mr-IN': row('ऐकत आहे', 'विचार करत आहे', 'बोलत आहे', 'थांबवले', 'माइक दाबा', 'सुरू करा', 'डाउनलोड', 'प्रिंट', 'शेअर', 'माझा डेटा हटवा', 'संभाषण', 'संभाषण डाउनलोड करा'),
  'gu-IN': row('સાંભળી રહ્યો છું', 'વિચારી રહ્યો છું', 'બોલી રહ્યો છું', 'થોભાવ્યું', 'માઇક દબાવો', 'શરૂ કરો', 'ડાઉનલોડ', 'પ્રિન્ટ', 'શેર', 'મારો ડેટા કાઢી નાખો', 'વાતચીત', 'વાતચીત ડાઉનલોડ કરો'),
  'bn-IN': row('শুনছি', 'ভাবছি', 'বলছি', 'বিরতি', 'মাইক চাপুন', 'শুরু করুন', 'ডাউনলোড', 'প্রিন্ট', 'শেয়ার', 'আমার ডেটা মুছুন', 'কথোপকথন', 'কথোপকথন ডাউনলোড'),
  'od-IN': row('ଶୁଣୁଛି', 'ଭାବୁଛି', 'କହୁଛି', 'ବିରତ', 'ମାଇକ୍ ଦବାନ୍ତୁ', 'ଆରମ୍ଭ କରନ୍ତୁ', 'ଡାଉନଲୋଡ୍', 'ପ୍ରିଣ୍ଟ', 'ଶେୟାର', 'ମୋ ଡାଟା ହଟାନ୍ତୁ', 'ବାର୍ତ୍ତାଳାପ', 'ବାର୍ତ୍ତାଳାପ ଡାଉନଲୋଡ୍'),
  'pa-IN': row('ਸੁਣ ਰਿਹਾ ਹਾਂ', 'ਸੋਚ ਰਿਹਾ ਹਾਂ', 'ਬੋਲ ਰਿਹਾ ਹਾਂ', 'ਰੁਕਿਆ ਹੋਇਆ', 'ਮਾਈਕ ਦਬਾਓ', 'ਸ਼ੁਰੂ ਕਰੋ', 'ਡਾਊਨਲੋਡ', 'ਪ੍ਰਿੰਟ', 'ਸਾਂਝਾ ਕਰੋ', 'ਮੇਰਾ ਡੇਟਾ ਮਿਟਾਓ', 'ਗੱਲਬਾਤ', 'ਗੱਲਬਾਤ ਡਾਊਨਲੋਡ'),
};

// [native, english] for a status key; falls back to Telugu table.
export const tr = (lang, key) => [(STATUS[lang] || STATUS[DEFAULT_LANG])[key], EN[key]];

// BCP-47 tag browsers understand: Odia is "or", not "od".
export const bcp = (lang) => (lang || DEFAULT_LANG).replace(/^od/, 'or');
export const iso2 = (lang) => bcp(lang).slice(0, 2);
