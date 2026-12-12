// Pieces every admin page shares: page header, search box, tabs, pagination and the side panel for details.
import { useEffect, useId, useRef } from 'react';
import { ask } from './components/Confirm.jsx';
import { navigate } from './router.js';

export function useUnsavedGuard(dirty, name) {
  useEffect(() => {
    if (!dirty) return undefined;
    let leaving = false;
    const unload = (e) => { if (!leaving) { e.preventDefault(); e.returnValue = ''; } };
    const click = (e) => {
      const link = e.target.closest?.('a[href]');
      if (!link || e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey || link.target || link.hasAttribute('download')) return;
      const to = new URL(link.href, location.href);
      if (to.href === location.href) return;
      e.preventDefault();
      e.stopImmediatePropagation();
      ask({ title: 'Not saved yet', message: `Changes to "${name}" have not been saved. Leave without saving?`, confirmLabel: 'Leave without saving' })
        .then((yes) => { if (yes) { leaving = true; navigate(to.href); } });
    };
    addEventListener('beforeunload', unload);
    document.addEventListener('click', click, true);
    return () => { removeEventListener('beforeunload', unload); document.removeEventListener('click', click, true); };
  }, [dirty, name]);
}

export const PageHead = ({ title, sub, children }) => (
  <header className="adm-head"><div><h2>{title}</h2>{sub && <p className="adm-msg">{sub}</p>}</div><div className="adm-row">{children}</div></header>
);

export const Search = ({ value, onChange, placeholder }) => (
  <input type="search" className="adm-search" value={value} onChange={(e) => onChange(e.target.value)} placeholder={placeholder} aria-label={placeholder} />
);

// items: [[id, label, count?]]
export const Tabs = ({ items, value, onChange, label }) => (
  <div className="adm-tabs" role="group" aria-label={label}>
    {items.map(([id, text, n]) => (
      <button key={id} type="button" aria-pressed={id === value} onClick={() => onChange(id)}>{text}{n != null && <span>{n}</span>}</button>
    ))}
  </div>
);

export function Pager({ page, size, total, onPage }) {
  const pages = Math.max(1, Math.ceil(total / size));
  if (!total) return null;
  return (
    <nav className="adm-pager" aria-label="Pages">
      <span>{(page - 1) * size + 1} to {Math.min(page * size, total)} of {total.toLocaleString()}</span>
      <button type="button" disabled={page <= 1} onClick={() => onPage(page - 1)}>Previous</button>
      <span>Page {page} of {pages}</span>
      <button type="button" disabled={page >= pages} onClick={() => onPage(page + 1)}>Next</button>
    </nav>
  );
}

export const Empty = ({ title, children }) => <div className="adm-empty"><b>{title}</b>{children && <p>{children}</p>}</div>;

// Not a native modal dialog: the microphone button and the confirm popup must stay usable on top of it.
export function Drawer({ title, sub, onClose, footer, children }) {
  const box = useRef(null);
  const id = useId();
  const close = useRef(onClose);
  close.current = onClose;
  useEffect(() => {
    const opener = document.activeElement;
    box.current.focus();
    const key = (e) => { if (e.key === 'Escape' && !document.querySelector('.confirm-backdrop')) close.current(); };
    document.addEventListener('keydown', key);
    return () => { document.removeEventListener('keydown', key); opener?.focus?.(); };
  }, []);
  return (
    <>
      <div className="adm-scrim" onClick={onClose} />
      <aside className="adm-drawer" role="dialog" aria-labelledby={id} tabIndex={-1} ref={box}>
        <header><div><h3 id={id}>{title}</h3>{sub && <p className="adm-msg">{sub}</p>}</div><button type="button" onClick={onClose}>Close</button></header>
        <div className="adm-drawer-body">{children}</div>
        {footer && <footer className="adm-row">{footer}</footer>}
      </aside>
    </>
  );
}
