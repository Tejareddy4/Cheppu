import { LANGS, SHOWN_LANGS } from './languages.js';
import translations from './siteTranslations.json' with { type: 'json' };

export const supportedLanguage = (code) => LANGS.some((language) => language.code === code);

/** English until the visitor picks another language that is on offer. */
export const preferredLanguage = (stored) => (SHOWN_LANGS.some(({ code }) => code === stored) ? stored : 'en-IN');
export function savedLanguage() {
  try { return preferredLanguage(localStorage.getItem('site_lang')); } catch { return 'en-IN'; }
}

// Published content without a translation retains its original English wording.
export function translate(lang, en, te) {
  const value = lang === 'te-IN' ? te : translations[lang]?.[en];
  return typeof value === 'string' && value ? value : en;
}
