import { createContext, lazy, Suspense, useContext, useEffect, useRef, useState } from 'react';
import { usePath } from './router.js';
import useAssistantFocus from './hooks/useAssistantFocus.js';
import Toasts from './components/Toasts.jsx';
import { hush, SpeakButton } from './voice.jsx';
import Home from './Home.jsx';
import Guide from './Guide.jsx';
import Contact from './Contact.jsx';
import CitizenChat from './components/CitizenChat.jsx';
import LanguageWelcome from './components/LanguageWelcome.jsx';
import { LANGS, bcp } from './languages.js';
import { preferredLanguage, supportedLanguage, translate } from './siteLanguage.js';
import { Meetings, NotFound, Notices, Service, Services } from './pages.jsx';
import './site.css';

const Forms = lazy(() => import('./Forms.jsx'));
const Track = lazy(() => import('./Track.jsx'));

const Ctx = createContext(null);
/** Selected speech language and translated copy for every public page. */
export const useSite = () => useContext(Ctx);

const saved = (k) => { try { return localStorage.getItem(k); } catch { return null; } };
const save = (k, v) => { try { localStorage.setItem(k, v); } catch { /* private mode */ } };

const NAV = [
  ['/', 'Home', 'హోమ్'], ['/guide', 'How it works', 'ఎలా ఉపయోగించాలి'],
  ['/services', 'Services', 'సేవలు'], ['/forms', 'Forms', 'ఫారాలు'], ['/meetings', 'Meetings', 'సమావేశాలు'],
  ['/notices', 'Notices and orders', 'ప్రకటనలు, ఉత్తర్వులు'], ['/track', 'Track a request', 'అర్జీ స్థితి'],
  ['/contact', 'Call & support', 'ఫోన్ మరియు సహాయం'],
];
const SIZES = [['1', 'A−', 'Smaller text', 'చిన్న అక్షరాలు'], ['2', 'A', 'Normal text', 'సాధారణ అక్షరాలు'], ['3', 'A+', 'Larger text', 'పెద్ద అక్షరాలు']];

const Brand = () => (
  <a className="site-brand" href="/">
    <img src="/icons/cheppu-192.svg" alt="" width="48" height="48" />
    <span><strong lang="te">చెప్పు</strong><em lang="en">Cheppu</em></span>
  </a>
);

/** The title block of every inner page: where you are, what this is, and a button that reads it aloud. */
export function PageHead({ title, lede, crumbs = [], children, image }) {
  const { lang, t } = useSite();
  useEffect(() => { document.title = `${title} · Cheppu`; }, [title]);
  return (
    <div className="pagehead">
      <div className="wrap">
        <nav className="crumbs" aria-label={t('You are here', 'మీరు ఇక్కడ ఉన్నారు')}>
          <ol>
            <li><a href="/">{t('Home', 'హోమ్')}</a></li>
            {crumbs.map(([href, name]) => <li key={href}><a href={href}>{name}</a></li>)}
            <li aria-current="page">{title}</li>
          </ol>
        </nav>
        <div className={image ? 'pagehead-illustrated' : undefined}>
          <div>
            <h1>{title}</h1>
            {lede && <p className="lede">{lede}</p>}
            <div className="row">{lede && <SpeakButton text={`${title}. ${lede}`} lang={lang} label={t('Hear this', 'వినండి')} />}{children}</div>
          </div>
          {image && <img src={image.src} alt={image.alt} width={image.width} height={image.height} decoding="async" />}
        </div>
      </div>
      <div className="band" aria-hidden="true" />
    </div>
  );
}

function Page({ path }) {
  const [, a, b, extra] = path.replace(/\/+$/, '').split('/');
  if (extra) return <NotFound />;
  if (!a) return <Home />;
  if (a === 'services') return b ? <Service key={b} id={b} /> : <Services />;
  if (a === 'forms') return <Forms key={b || 'all'} id={b} />;
  if (b) return <NotFound />;
  if (a === 'meetings') return <Meetings />;
  if (a === 'notices') return <Notices />;
  if (a === 'track') return <Track />;
  if (a === 'guide') return <Guide />;
  if (a === 'contact') return <Contact />;
  return <NotFound />;
}

export default function Site() {
  useAssistantFocus();
  const path = usePath();
  const [lang, setLang] = useState(() => preferredLanguage(saved('site_lang'), navigator.languages));
  const [welcome, setWelcome] = useState(() => !supportedLanguage(saved('site_lang')));
  const languageSelect = useRef(null);
  const [size, setSize] = useState(() => saved('site_size') || '2');
  const [hc, setHc] = useState(() => saved('site_hc') === '1');
  const [menu, setMenu] = useState(false);
  const main = useRef(null);
  const first = useRef(true);
  const t = (en, te) => translate(lang, en, te);
  const closeWelcome = () => { setWelcome(false); requestAnimationFrame(() => languageSelect.current?.focus()); };
  const chooseLanguage = (code) => {
    if (!supportedLanguage(code)) return;
    hush(); setLang(code); save('site_lang', code); closeWelcome();
  };

  useEffect(() => { document.documentElement.lang = bcp(lang).slice(0, 2); }, [lang]);
  useEffect(() => { document.documentElement.dataset.size = size; save('site_size', size); }, [size]);
  useEffect(() => { document.documentElement.classList.toggle('hc', hc); save('site_hc', hc ? '1' : '0'); }, [hc]);
  useEffect(() => {
    setMenu(false);
    hush();
    if (first.current) { first.current = false; return; }
    main.current?.focus({ preventScroll: true }); // keyboard and screen-reader users land on the new page
  }, [path]);

  const current = (href) => (path === href || path.startsWith(`${href}/`) ? 'page' : undefined);
  return (
    <Ctx.Provider value={{ lang, t }}>
      <div className="site">
        <Toasts />
        <a className="skip-link" href="#main">{t('Skip to the content', 'నేరుగా విషయానికి')}</a>
        <div className="topbar">
          <div className="wrap">
            <p>{t('Help with village office work, by voice', 'గ్రామ కార్యాలయ పనులకు మాటల్లో సహాయం')}</p>
            <div className="tools">
              <div className="sizes" role="group" aria-label={t('Text size', 'అక్షరాల పరిమాణం')}>
                {SIZES.map(([v, sign, en, te]) => <button key={v} type="button" aria-pressed={size === v} aria-label={t(en, te)} onClick={() => setSize(v)}>{sign}</button>)}
              </div>
              <button type="button" aria-pressed={hc} onClick={() => setHc(!hc)}>{t('Contrast', 'కాంట్రాస్ట్')}</button>
              <select ref={languageSelect} className="lang" aria-label={t('Language', 'భాష')} value={lang} onChange={(e) => chooseLanguage(e.target.value)}>
                {LANGS.map((language) => <option key={language.code} value={language.code} lang={bcp(language.code)}>{language.name}{language.en !== language.name ? ` · ${language.en}` : ''}</option>)}
              </select>
            </div>
          </div>
        </div>
        <header className="masthead">
          <div className="wrap">
            <Brand />
            <a className="btn gold" href="/kiosk">{t('Speak to Cheppu', 'చెప్పుతో మాట్లాడండి')}</a>
            <button type="button" className="menu-btn" aria-expanded={menu} aria-controls="site-nav" onClick={() => setMenu(!menu)}>{menu ? t('Close', 'మూసివేయి') : t('Menu', 'మెనూ')}</button>
          </div>
        </header>
        <nav id="site-nav" className={`site-nav${menu ? ' is-open' : ''}`} aria-label={t('Main', 'ముఖ్య మెనూ')}>
          <ul className="wrap">{NAV.map(([href, en, te]) => <li key={href}><a href={href} aria-current={current(href)}>{t(en, te)}</a></li>)}</ul>
          <div className="scallop" aria-hidden="true" />
        </nav>
        <main id="main" ref={main} tabIndex={-1}><Suspense fallback={<p className="wrap empty">{t('Loading…', 'వస్తోంది…')}</p>}><Page path={path} /></Suspense></main>
        <footer className="footer">
          <div className="scallop up" aria-hidden="true" />
          <div className="wrap foot-grid">
            <div>
              <Brand />
              <p>{t('Cheppu helps you write letters and fill government forms by speaking. It is not a government department. The office makes every decision.',
                'మాట్లాడి లేఖలు రాయడానికి, ప్రభుత్వ ఫారాలు నింపడానికి చెప్పు సహాయం చేస్తుంది. ఇది ప్రభుత్వ శాఖ కాదు. ప్రతి నిర్ణయం కార్యాలయానిదే.')}</p>
            </div>
            <div><h2>{t('On this site', 'ఈ సైట్‌లో')}</h2><ul>{NAV.map(([href, en, te]) => <li key={href}><a href={href}>{t(en, te)}</a></li>)}</ul></div>
            <div><h2>{t('Government sites', 'ప్రభుత్వ సైట్లు')}</h2><ul>
              <li><a href="https://prajavani.cgg.gov.in/" target="_blank" rel="noreferrer">Prajavani, Telangana</a></li>
              <li><a href="https://ts.meeseva.telangana.gov.in/" target="_blank" rel="noreferrer">MeeSeva</a></li>
              <li><a href="https://pgportal.gov.in" target="_blank" rel="noreferrer">CPGRAMS</a></li>
              <li><a href="/admin">{t('Office sign in', 'కార్యాలయ లాగిన్')}</a></li>
            </ul></div>
          </div>
        </footer>
        <CitizenChat />
        {welcome && <LanguageWelcome onChoose={chooseLanguage} onClose={closeWelcome} />}
      </div>
    </Ctx.Provider>
  );
}
