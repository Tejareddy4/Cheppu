import { useEffect } from 'react';
import { useLocation } from '../router.js';
import '../assistant-actions.css';

export default function useAssistantFocus() {
  const route = useLocation();
  useEffect(() => {
    const id = location.hash.slice(1);
    if (!['service-eligibility', 'service-documents', 'service-sources'].includes(id)) return undefined;
    let target, observer, timer;
    const focus = () => {
      // A closing modal can otherwise restore focus over the destination after navigation.
      if (document.querySelector('dialog[open]')) return;
      target = document.getElementById(id);
      if (!target) return;
      const wanted = location.pathname === '/admin/services' ? new URLSearchParams(location.search).get('s') : null;
      if (wanted && target.closest('[data-service-key]')?.dataset.serviceKey !== wanted) { target = null; return; }
      target.classList.add('assistant-focus');
      target.focus({ preventScroll: true });
      if (document.activeElement !== target) return;
      observer?.disconnect();
      clearTimeout(timer);
      target.scrollIntoView({ block: 'center', behavior: 'instant' });
    };
    // Service details load asynchronously. Observe insertion, not arbitrary selectors from the model.
    observer = new MutationObserver(focus);
    observer.observe(document.body, { childList: true, subtree: true, attributes: true, attributeFilter: ['open'] });
    timer = setTimeout(() => observer.disconnect(), 15000);
    focus();
    return () => { observer.disconnect(); clearTimeout(timer); target?.classList.remove('assistant-focus'); };
  }, [route]);
}
