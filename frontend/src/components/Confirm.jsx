import { useEffect, useRef, useState } from 'react';

let open = null; // set while <Confirm /> is mounted

/**
 * A styled replacement for the browser's plain confirm(): `if (await ask({ title, message, confirmLabel: 'Remove' })) …`.
 * Resolves false when no dialog is mounted (falls back to window.confirm), so callers never hang.
 */
export function ask(opts) {
  return open
    ? new Promise((resolve) => open({ confirmLabel: 'Confirm', danger: true, ...opts, resolve }))
    : Promise.resolve(window.confirm(opts?.message || opts?.title || 'Are you sure?'));
}

/** Mount once in the admin shell. Escape, the backdrop and Cancel all resolve false; Enter confirms. */
export default function Confirm() {
  const [state, setState] = useState(null);
  const cancelRef = useRef(null);
  useEffect(() => {
    open = setState;
    return () => { open = null; };
  }, []);
  useEffect(() => {
    if (!state) return;
    cancelRef.current?.focus(); // the safe choice gets the focus first
    const key = (e) => {
      if (e.key === 'Escape') done(false);
      if (e.key === 'Enter') done(true);
    };
    window.addEventListener('keydown', key);
    return () => window.removeEventListener('keydown', key);
  }, [state]);
  const done = (v) => { state?.resolve(v); setState(null); };
  if (!state) return null;
  return (
    <div className="confirm-backdrop" onClick={() => done(false)}>
      <div className="confirm-card" role="dialog" aria-modal="true" aria-labelledby="confirm-title" onClick={(e) => e.stopPropagation()}>
        <h3 id="confirm-title">{state.title}</h3>
        <p>{state.message}</p>
        <div className="confirm-row">
          <button ref={cancelRef} type="button" onClick={() => done(false)}>Cancel</button>
          <button type="button" className={`confirm-go ${state.danger ? 'danger' : 'ok'}`} onClick={() => done(true)}>{state.confirmLabel}</button>
        </div>
      </div>
    </div>
  );
}
