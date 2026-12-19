// A second boundary on navigation: no external destinations, API calls or arbitrary model URLs.
const STAFF = new Set(['overview', 'desk', 'submissions', 'citizens', 'services', 'forms', 'notices', 'meetings', 'knowledge', 'whatsapp', 'calls', 'quality', 'campaigns', 'ai', 'settings']);
const PUBLIC = new Set(['kiosk', 'services', 'forms', 'meetings', 'notices', 'track', 'contact', 'guide']);
const SECTIONS = new Set(['eligibility', 'documents', 'sources']);

export function actionHref(action, audience = 'citizen') {
  if (action?.kind !== 'navigate' || typeof action.id !== 'string' || typeof action.label !== 'string') return null;
  const [kind, key, section, extra] = action.id.split(':');
  if (extra !== undefined || !/^[a-z_]+$/.test(key || '')) return null;
  let href;
  if (kind === 'service' && SECTIONS.has(section)) {
    href = audience === 'admin' ? `/admin/services?s=${key}#service-${section}` : `/services/${key}#service-${section}`;
  } else if (kind === 'page' && section === undefined && (audience === 'admin' ? STAFF : PUBLIC).has(key)) {
    href = audience === 'admin' ? `/admin/${key}` : `/${key}`;
  }
  return href && action.href === href ? href : null;
}

export function openAssistantAction(action, audience, close) {
  const href = actionHref(action, audience);
  if (!href) return false;
  close?.();
  // Normal link handling preserves history and the service editor's unsaved-changes confirmation.
  requestAnimationFrame(() => {
    const link = document.createElement('a');
    link.href = href;
    link.hidden = true;
    document.body.append(link);
    link.click();
    link.remove();
  });
  return true;
}
