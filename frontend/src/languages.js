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

export const DEFAULT_LANG = 'te-IN';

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
const LEGACY = { listening: 'Listening', thinking: 'Thinking', speaking: 'Speaking', paused: 'Paused', tapMic: 'Tap the mic', start: 'Start' };
export const tr = (lang, key) => { const value = STATUS[lang]?.[key] || LEGACY[key] || STATUS[DEFAULT_LANG]?.[key] || key; return [value, value]; };

export const bcp = (lang) => (lang || DEFAULT_LANG).replace(/^od/, 'or');
export const iso2 = (lang) => bcp(lang).slice(0, 2);
