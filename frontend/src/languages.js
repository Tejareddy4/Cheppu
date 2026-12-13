import translations from './siteTranslations.json' with { type: 'json' };

// Native names are the only visible labels in the language picker.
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

// What citizens can pick today. The other languages stay fully translated: add a code here to show one.
export const SHOWN_LANGS = LANGS.filter(({ code }) => ['te-IN', 'hi-IN', 'en-IN', 'kn-IN', 'ta-IN'].includes(code));

export const DEFAULT_LANG = 'te-IN';
export const NEW_LABEL = {
  'te-IN': 'కొత్తది', 'hi-IN': 'नया', 'en-IN': 'New', 'ta-IN': 'புதியது',
  'kn-IN': 'ಹೊಸದು', 'ml-IN': 'പുതിയത്', 'mr-IN': 'नवीन', 'gu-IN': 'નવું',
  'bn-IN': 'নতুন', 'od-IN': 'ନୂଆ', 'pa-IN': 'ਨਵਾਂ',
};

// Short, visible guidance complements the spoken prompts.
const EN_GUIDE = {
  choose: 'Choose your language',
  start: 'I will help you explain your problem and prepare a letter.',
  connecting: 'Connecting the voice… one moment',
  drafting: 'I am writing your letter now — one moment…',
  idle: 'Ready to listen', listening: 'Listening now', thinking: 'One moment',
  speaking: 'Speaking to you', paused: 'Paused', continue: 'Tap to continue',
  tap: 'Tap to speak', stop: 'Tap when finished', skip: 'Tap to skip',
  type: 'Type your answer', placeholder: 'Write your answer here', send: 'Send answer',
  micError: 'Microphone unavailable. You can type your answer below.',
};
export const GUIDE = {
  'en-IN': EN_GUIDE,
  'te-IN': { ...EN_GUIDE, choose: 'మీ భాషను ఎంచుకోండి', start: 'మీ సమస్య చెప్పండి. మీ కోసం లేఖ తయారు చేస్తాను.', connecting: 'వాయిస్ కనెక్ట్ అవుతోంది… ఒక్క క్షణం', drafting: 'మీ లేఖ రాస్తున్నాను — ఒక్క క్షణం…', idle: 'వినడానికి సిద్ధంగా ఉన్నాను', listening: 'వింటున్నాను', thinking: 'ఒక్క క్షణం', speaking: 'మీతో మాట్లాడుతున్నాను', paused: 'ఆపివేయబడింది', continue: 'కొనసాగించడానికి నొక్కండి', tap: 'మాట్లాడటానికి నొక్కండి', stop: 'చెప్పాక నొక్కండి', skip: 'దాటవేయడానికి నొక్కండి', type: 'టైప్ చేసి చెప్పండి', placeholder: 'మీ సమాధానం ఇక్కడ రాయండి', send: 'పంపండి', micError: 'మైక్రోఫోన్ అందుబాటులో లేదు. కింద టైప్ చేసి చెప్పండి.' },
  'hi-IN': { ...EN_GUIDE, choose: 'अपनी भाषा चुनें', start: 'अपनी समस्या बताइए। मैं आपका पत्र तैयार करूँगा।', idle: 'सुनने के लिए तैयार हूँ', listening: 'सुन रहा हूँ', thinking: 'एक क्षण', speaking: 'आपसे बात कर रहा हूँ', paused: 'रुका हुआ है', continue: 'आगे बढ़ने के लिए दबाएँ', tap: 'बोलने के लिए दबाएँ', stop: 'बोलने के बाद दबाएँ', skip: 'आगे बढ़ने के लिए दबाएँ', type: 'जवाब लिखें', placeholder: 'अपना जवाब यहाँ लिखें', send: 'जवाब भेजें', micError: 'माइक्रोफ़ोन उपलब्ध नहीं है। नीचे जवाब लिखें।' },
  'ta-IN': { ...EN_GUIDE, idle: 'கேட்கத் தயார்', listening: 'கேட்கிறேன்', thinking: 'ஒரு நிமிடம்', speaking: 'உங்களிடம் பேசுகிறேன்', paused: 'நிறுத்தப்பட்டுள்ளது', continue: 'தொடரத் தட்டுங்கள்', tap: 'பேசத் தட்டுங்கள்', stop: 'பேசி முடித்ததும் தட்டுங்கள்', skip: 'தவிர்க்கத் தட்டுங்கள்', type: 'பதிலை எழுதுங்கள்', placeholder: 'உங்கள் பதிலை இங்கே எழுதுங்கள்', send: 'பதிலை அனுப்பு', micError: 'மைக் கிடைக்கவில்லை. கீழே பதிலை எழுதுங்கள்.' },
  'kn-IN': { ...EN_GUIDE, idle: 'ಕೇಳಲು ಸಿದ್ಧ', listening: 'ಕೇಳುತ್ತಿದ್ದೇನೆ', thinking: 'ಒಂದು ಕ್ಷಣ', speaking: 'ಮಾತನಾಡುತ್ತಿದ್ದೇನೆ', paused: 'ನಿಲ್ಲಿಸಲಾಗಿದೆ', continue: 'ಮುಂದುವರಿಸಲು ಒತ್ತಿ', tap: 'ಮಾತನಾಡಲು ಒತ್ತಿ', stop: 'ಮಾತು ಮುಗಿದ ಮೇಲೆ ಒತ್ತಿ', skip: 'ಬಿಟ್ಟು ಮುಂದುವರಿಯಲು ಒತ್ತಿ', type: 'ಉತ್ತರ ಬರೆಯಿರಿ', placeholder: 'ನಿಮ್ಮ ಉತ್ತರವನ್ನು ಇಲ್ಲಿ ಬರೆಯಿರಿ', send: 'ಉತ್ತರ ಕಳುಹಿಸಿ', micError: 'ಮೈಕ್ರೊಫೋನ್ ಲಭ್ಯವಿಲ್ಲ. ಕೆಳಗೆ ಉತ್ತರ ಬರೆಯಿರಿ.' },
  'ml-IN': { ...EN_GUIDE, idle: 'കേൾക്കാൻ തയ്യാറാണ്', listening: 'കേൾക്കുന്നു', thinking: 'ഒരു നിമിഷം', speaking: 'സംസാരിക്കുന്നു', paused: 'നിർത്തിയിരിക്കുന്നു', continue: 'തുടരാൻ അമർത്തൂ', tap: 'സംസാരിക്കാൻ അമർത്തൂ', stop: 'പറഞ്ഞു കഴിഞ്ഞാൽ അമർത്തൂ', skip: 'ഒഴിവാക്കാൻ അമർത്തൂ', type: 'ഉത്തരം എഴുതൂ', placeholder: 'നിങ്ങളുടെ ഉത്തരം ഇവിടെ എഴുതൂ', send: 'ഉത്തരം അയയ്ക്കൂ', micError: 'മൈക്രോഫോൺ ലഭ്യമല്ല. താഴെ ഉത്തരം എഴുതൂ.' },
  'mr-IN': { ...EN_GUIDE, idle: 'ऐकायला तयार आहे', listening: 'ऐकत आहे', thinking: 'एक क्षण', speaking: 'बोलत आहे', paused: 'थांबले आहे', continue: 'पुढे जाण्यासाठी दाबा', tap: 'बोलण्यासाठी दाबा', stop: 'बोलून झाल्यावर दाबा', skip: 'पुढे जाण्यासाठी दाबा', type: 'उत्तर लिहा', placeholder: 'तुमचे उत्तर येथे लिहा', send: 'उत्तर पाठवा', micError: 'मायक्रोफोन उपलब्ध नाही. खाली उत्तर लिहा.' },
  'gu-IN': { ...EN_GUIDE, idle: 'સાંભળવા તૈયાર છું', listening: 'સાંભળી રહ્યો છું', thinking: 'એક ક્ષણ', speaking: 'વાત કરી રહ્યો છું', paused: 'થોભેલું છે', continue: 'આગળ વધવા દબાવો', tap: 'બોલવા દબાવો', stop: 'બોલી લો પછી દબાવો', skip: 'આગળ વધવા દબાવો', type: 'જવાબ લખો', placeholder: 'તમારો જવાબ અહીં લખો', send: 'જવાબ મોકલો', micError: 'માઇક્રોફોન ઉપલબ્ધ નથી. નીચે જવાબ લખો.' },
  'bn-IN': { ...EN_GUIDE, idle: 'শুনতে প্রস্তুত', listening: 'শুনছি', thinking: 'একটু অপেক্ষা করুন', speaking: 'কথা বলছি', paused: 'থামানো হয়েছে', continue: 'চালিয়ে যেতে চাপুন', tap: 'বলতে চাপুন', stop: 'বলা শেষ হলে চাপুন', skip: 'এড়িয়ে যেতে চাপুন', type: 'উত্তর লিখুন', placeholder: 'আপনার উত্তর এখানে লিখুন', send: 'উত্তর পাঠান', micError: 'মাইক্রোফোন পাওয়া যাচ্ছে না। নিচে উত্তর লিখুন।' },
  'od-IN': { ...EN_GUIDE, idle: 'ଶୁଣିବାକୁ ପ୍ରସ୍ତୁତ', listening: 'ଶୁଣୁଛି', thinking: 'ଟିକେ ଅପେକ୍ଷା କରନ୍ତୁ', speaking: 'କହୁଛି', paused: 'ଅଟକିଛି', continue: 'ଆଗକୁ ଯିବାକୁ ଦବାନ୍ତୁ', tap: 'କହିବାକୁ ଦବାନ୍ତୁ', stop: 'କହିସାରି ଦବାନ୍ତୁ', skip: 'ଛାଡ଼ିବାକୁ ଦବାନ୍ତୁ', type: 'ଉତ୍ତର ଲେଖନ୍ତୁ', placeholder: 'ଆପଣଙ୍କ ଉତ୍ତର ଏଠାରେ ଲେଖନ୍ତୁ', send: 'ଉତ୍ତର ପଠାନ୍ତୁ', micError: 'ମାଇକ୍ରୋଫୋନ୍ ମିଳୁନାହିଁ। ତଳେ ଉତ୍ତର ଲେଖନ୍ତୁ।' },
  'pa-IN': { ...EN_GUIDE, idle: 'ਸੁਣਨ ਲਈ ਤਿਆਰ ਹਾਂ', listening: 'ਸੁਣ ਰਿਹਾ ਹਾਂ', thinking: 'ਇੱਕ ਪਲ', speaking: 'ਗੱਲ ਕਰ ਰਿਹਾ ਹਾਂ', paused: 'ਰੋਕਿਆ ਹੋਇਆ ਹੈ', continue: 'ਅੱਗੇ ਜਾਣ ਲਈ ਦਬਾਓ', tap: 'ਬੋਲਣ ਲਈ ਦਬਾਓ', stop: 'ਬੋਲ ਕੇ ਦਬਾਓ', skip: 'ਛੱਡਣ ਲਈ ਦਬਾਓ', type: 'ਜਵਾਬ ਲਿਖੋ', placeholder: 'ਆਪਣਾ ਜਵਾਬ ਇੱਥੇ ਲਿਖੋ', send: 'ਜਵਾਬ ਭੇਜੋ', micError: 'ਮਾਈਕ੍ਰੋਫੋਨ ਉਪਲਬਧ ਨਹੀਂ ਹੈ। ਹੇਠਾਂ ਜਵਾਬ ਲਿਖੋ।' },
};
export const guideFor = (lang) => Object.fromEntries(Object.entries(GUIDE[lang] || EN_GUIDE).map(([key, value]) =>
  [key, value === EN_GUIDE[key] ? translations[lang]?.[value] || value : value]));

// Short action labels are localized for every supported language.
const LABELS = {
  'te-IN': ['డౌన్‌లోడ్','షేర్','ప్రింట్','తీసుకెళ్లాల్సినవి','మళ్లీ ప్రారంభించు','తొలగించు','లేఖ సిద్ధం','సరే','మార్చు','వినిపించలేదు, మళ్లీ చెప్పండి'],
  'hi-IN': ['डाउनलोड','शेयर','प्रिंट','क्या ले जाना है','फिर शुरू करें','हटाएं','पत्र तैयार','ठीक','बदलें','सुनाई नहीं दिया, फिर कहें'],
  'en-IN': ['Download','Share','Print','What to take','Start over','Delete','Letter ready','Fine','Change','I didn’t hear you. Please say that again.'],
  'ta-IN': ['பதிவிறக்கு','பகிர்','அச்சிடு','எடுத்துச் செல்ல','மீண்டும் தொடங்கு','நீக்கு','கடிதம் தயார்','சரி','மாற்று','கேட்கவில்லை, மீண்டும் சொல்லுங்கள்'],
  'kn-IN': ['ಡೌನ್‌ಲೋಡ್','ಹಂಚಿಕೊಳ್ಳಿ','ಮುದ್ರಿಸಿ','ತೆಗೆದುಕೊಂಡು ಹೋಗಿ','ಮತ್ತೆ ಪ್ರಾರಂಭಿಸಿ','ಅಳಿಸಿ','ಪತ್ರ ಸಿದ್ಧ','ಸರಿ','ಬದಲಿಸಿ','ಕೇಳಿಸಲಿಲ್ಲ, ಮತ್ತೆ ಹೇಳಿ'],
  'ml-IN': ['ഡൗൺലോഡ്','പങ്കിടുക','പ്രിന്റ്','കൊണ്ടുപോകേണ്ടത്','വീണ്ടും തുടങ്ങുക','ഇല്ലാതാക്കുക','കത്ത് തയ്യാറായി','ശരി','മാറ്റുക','കേട്ടില്ല, വീണ്ടും പറയൂ'],
  'mr-IN': ['डाउनलोड','शेअर','प्रिंट','सोबत काय न्यावे','पुन्हा सुरू करा','हटवा','पत्र तयार','ठीक','बदला','ऐकू आले नाही, पुन्हा सांगा'],
  'gu-IN': ['ડાઉનલોડ','શેર','પ્રિન્ટ','સાથે શું લઈ જવું','ફરી શરૂ કરો','કાઢી નાખો','પત્ર તૈયાર','બરાબર','બદલો','સંભળાયું નહીં, ફરી કહો'],
  'bn-IN': ['ডাউনলোড','শেয়ার','প্রিন্ট','সঙ্গে কী নেবেন','আবার শুরু','মুছুন','চিঠি তৈরি','ঠিক আছে','পরিবর্তন','শুনতে পাইনি, আবার বলুন'],
  'od-IN': ['ଡାଉନଲୋଡ୍','ସେୟାର','ପ୍ରିଣ୍ଟ','ସାଙ୍ଗରେ କଣ ନେବେ','ପୁଣି ଆରମ୍ଭ','ମେଟାନ୍ତୁ','ଚିଠି ପ୍ରସ୍ତୁତ','ଠିକ୍','ବଦଳାନ୍ତୁ','ଶୁଣି ପାରିଲି ନାହିଁ, ପୁଣି କୁହନ୍ତୁ'],
  'pa-IN': ['ਡਾਊਨਲੋਡ','ਸਾਂਝਾ ਕਰੋ','ਪ੍ਰਿੰਟ','ਨਾਲ ਕੀ ਲੈਣਾ ਹੈ','ਮੁੜ ਸ਼ੁਰੂ ਕਰੋ','ਮਿਟਾਓ','ਚਿੱਠੀ ਤਿਆਰ','ਠੀਕ','ਬਦਲੋ','ਸੁਣਿਆ ਨਹੀਂ, ਫਿਰ ਦੱਸੋ'],
};
const KEYS = ['download','share','print','whatToTake','startOver','deleteData','letterReady','reviewFine','reviewChange','didNotHear'];
export const STATUS = Object.fromEntries(LANGS.map(({ code }) => [code, Object.fromEntries(KEYS.map((key, i) => [key, LABELS[code][i]]))]));

export const bcp = (lang) => (lang || DEFAULT_LANG).replace(/^od/, 'or');
export const iso2 = (lang) => bcp(lang).slice(0, 2);
