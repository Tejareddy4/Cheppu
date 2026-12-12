import { useEffect, useState } from 'react';
import './toasts.css';

// One tiny popup bus for the whole app: any flow can raise a dismissible error from anywhere.
const listeners = new Set();
let seq = 0;

/** Show an error popup: toast.push('Could not save: …'). Renders wherever <Toasts /> is mounted. */
export const toast = {
  push: (message) => {
    const msg = String(message || 'Something went wrong').trim() || 'Something went wrong';
    listeners.forEach((fn) => fn({ id: ++seq, msg }));
  },
};

/** Mount once per page (admin shell, form finder). The same error is never shown twice; at most 3 stack up. */
export default function Toasts() {
  const [items, setItems] = useState([]);
  useEffect(() => {
    const add = (t) => {
      setItems((cur) => (cur.some((x) => x.msg === t.msg) ? cur : [...cur, t].slice(-3)));
      setTimeout(() => setItems((cur) => cur.filter((x) => x.id !== t.id)), 9000);
    };
    listeners.add(add);
    return () => listeners.delete(add);
  }, []);
  const close = (id) => setItems((cur) => cur.filter((x) => x.id !== id));
  if (!items.length) return null;
  return (
    <div className="toasts" role="alert" aria-live="assertive">
      {items.map((t) => (
        <div key={t.id} className="toast">
          <span className="toast-msg">{t.msg}</span>
          <button type="button" className="toast-x" onClick={() => close(t.id)} aria-label="Dismiss">✕</button>
        </div>
      ))}
    </div>
  );
}
