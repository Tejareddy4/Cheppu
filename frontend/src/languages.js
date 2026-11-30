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

// Compact labels remain for the legacy standalone components; the stage has no status text.
const EN = { listening: 'Listening', thinking: 'Thinking', speaking: 'Speaking', paused: 'Paused', tapMic: 'Tap the mic', start: 'Start', download: 'Download', print: 'Print', share: 'Share', deleteData: 'Delete my data' };
export const STATUS = Object.fromEntries(LANGS.map(({ code }) => [code, EN]));
export const tr = (_lang, key) => [EN[key] || key, EN[key] || key];

export const bcp = (lang) => (lang || DEFAULT_LANG).replace(/^od/, 'or');
export const iso2 = (lang) => bcp(lang).slice(0, 2);
