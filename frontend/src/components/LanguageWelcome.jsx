import { useEffect, useRef } from 'react';
import { LANGS, bcp } from '../languages.js';
import { useSite } from '../Site.jsx';

export default function LanguageWelcome({ onChoose, onClose }) {
  const { lang, t } = useSite();
  const dialog = useRef(null);
  useEffect(() => {
    const node = dialog.current;
    node.showModal();
    node.querySelector(`[data-language="${lang}"]`)?.focus();
    return () => node.close();
  }, []);
  return <dialog ref={dialog} className="language-welcome" aria-labelledby="language-title" aria-describedby="language-help" onCancel={onClose}>
    <header><h2 id="language-title">{t('Choose your language', 'మీ భాషను ఎంచుకోండి')}</h2><button type="button" className="btn ghost" onClick={onClose} aria-label={t('Close', 'మూసివేయి')}>×</button></header>
    <p id="language-help">{t('Select a language to read, type or speak. You can change it at the top of any page.', 'చదవడానికి, టైప్ చేయడానికి లేదా మాట్లాడడానికి ఒక భాషను ఎంచుకోండి. ఏ పేజీలోనైనా పైన భాషను మార్చవచ్చు.')}</p>
    <div className="language-choices">{LANGS.map((language) => <button key={language.code} type="button" data-language={language.code} onClick={() => onChoose(language.code)}>
      <strong lang={bcp(language.code)}>{language.name}</strong><span lang="en">{language.en}</span>
    </button>)}</div>
  </dialog>;
}
