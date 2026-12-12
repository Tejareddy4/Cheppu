import { useSyncExternalStore } from 'react';

// Real addresses for every page: links push to history, back and forward work, and each address can be shared or reloaded.
const subs = new Set();
const emit = () => subs.forEach((f) => f());
window.addEventListener('popstate', emit); // the browser restores the scroll position itself

// The kiosk (full screen, live microphone), the admin and the public site have their own styles: moving between them loads the page fresh.
const zone = (path) => /^\/(kiosk|admin)(\/|$)/.exec(path)?.[1] || 'site';

export function navigate(to) {
  const url = new URL(to, location.href);
  if (url.origin !== location.origin || zone(url.pathname) !== zone(location.pathname)) { location.assign(url); return; }
  if (url.href !== location.href) history.pushState(null, '', url);
  emit();
  if (!url.hash) window.scrollTo({ top: 0, behavior: 'instant' });
}

export const usePath = () => useSyncExternalStore((f) => { subs.add(f); return () => subs.delete(f); }, () => location.pathname);

// Ordinary <a href> links become page changes without a reload. New-tab clicks, downloads, files and the API are left alone.
document.addEventListener('click', (e) => {
  const a = e.target.closest?.('a[href]');
  if (!a || e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey || a.target || a.hasAttribute('download')) return;
  const url = new URL(a.href, location.href);
  if (url.origin !== location.origin || url.pathname.startsWith('/api/') || /\.\w+$/.test(url.pathname)) return;
  if (url.hash && url.pathname === location.pathname) return; // jump within the page
  e.preventDefault();
  navigate(url);
});
