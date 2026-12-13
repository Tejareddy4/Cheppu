import assert from 'node:assert/strict';
import test from 'node:test';
import { actionHref, openAssistantAction } from '../src/assistantActions.js';
import { assistantCopy } from '../src/assistantCopy.js';

const action = (id, href) => ({ kind: 'navigate', id, href, label: 'Open' });
test('navigation keeps public and private destinations separate', () => {
  assert.equal(actionHref(action('page:submissions', '/admin/submissions')), null);
  assert.equal(actionHref(action('page:submissions', '/admin/submissions'), 'admin'), '/admin/submissions');
  assert.equal(actionHref(action('service:income_certificate:documents', '/services/income_certificate#service-documents')), '/services/income_certificate#service-documents');
  assert.equal(actionHref(action('service:income_certificate:documents', '/admin/services?s=income_certificate#service-documents'), 'admin'), '/admin/services?s=income_certificate#service-documents');
});
test('external, disguised and mutating destinations never become a link', () => {
  for (const href of ['https://evil.test', '//evil.test', 'javascript:alert(1)', '/api/admin/submissions', '/admin/services?save=1', '/services/income_certificate#anything']) {
    assert.equal(actionHref(action('page:services', href), 'admin'), null);
  }
  assert.equal(actionHref(action('service:..:documents', '/services/..#service-documents')), null);
  assert.equal(actionHref({ ...action('page:services', '/services'), kind: 'delete' }), null);
  assert.equal(openAssistantAction(action('page:services', '//evil.test'), 'citizen', () => assert.fail('must not close')), false);
});
test('every supported assistant language has its own labels', () => {
  const codes = ['en', 'te', 'hi', 'ta', 'kn', 'ml', 'mr', 'gu', 'bn', 'od', 'pa'];
  for (const code of codes) {
    const copy = assistantCopy(`${code}-IN`);
    assert.ok(Object.values(copy).every((value) => value.length > 0));
    if (code !== 'en') assert.notEqual(copy.title, 'Office assistant');
  }
});
