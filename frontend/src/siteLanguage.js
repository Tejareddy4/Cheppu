import { LANGS } from './languages.js';
import translations from './siteTranslations.json' with { type: 'json' };

export const supportedLanguage = (code) => LANGS.some((language) => language.code === code);

export function preferredLanguage(stored, browserLanguages = []) {
  if (supportedLanguage(stored)) return stored;
  for (const language of browserLanguages) {
    const code = `${language.toLowerCase().split('-')[0].replace(/^or$/, 'od')}-IN`;
    if (supportedLanguage(code)) return code;
  }
  return 'en-IN';
}

// Published content without a translation retains its original English wording.
export function translate(lang, en, te) {
  const value = lang === 'te-IN' ? te : translations[lang]?.[en];
  return typeof value === 'string' && value ? value : en;
}
