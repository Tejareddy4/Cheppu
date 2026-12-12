import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';
import test from 'node:test';

// Exercise the hook's event handling without mounting the admin or contacting auth.
const source = readFileSync(new URL('../src/AdminUi.jsx', import.meta.url), 'utf8');
const hook = source.slice(source.indexOf('export function useUnsavedGuard'), source.indexOf('export const PageHead')).replace('export ', '');

test('unsaved edits require confirmation before a link leaves the page', async () => {
  const listeners = new Map();
  const navigated = [];
  let cleanup, answer = false, prompts = 0;
  const add = (name, fn) => listeners.set(name, fn);
  const remove = (name) => listeners.delete(name);
  const context = vm.createContext({
    URL, location: { href: 'http://localhost/admin/services' },
    useEffect: (effect) => { cleanup = effect(); },
    addEventListener: add, removeEventListener: remove,
    document: { addEventListener: add, removeEventListener: remove },
    ask: async () => { prompts++; return answer; },
    navigate: (url) => navigated.push(url),
  });
  vm.runInContext(hook, context);
  context.useUnsavedGuard(false, 'Pension');
  assert.equal(listeners.size, 0);
  context.useUnsavedGuard(true, 'Pension');
  const click = (overrides = {}) => {
    const event = { button: 0, target: { closest: () => ({ href: 'http://localhost/admin/forms', hasAttribute: () => false }) },
      preventDefault() { this.prevented = true; }, stopImmediatePropagation() { this.stopped = true; }, ...overrides };
    listeners.get('click')(event);
    return event;
  };
  assert.equal(click({ ctrlKey: true }).prevented, undefined);
  assert.equal(prompts, 0);
  const cancelled = click();
  await Promise.resolve();
  assert.ok(cancelled.prevented && cancelled.stopped);
  assert.deepEqual(navigated, []);
  const unload = { preventDefault() { this.prevented = true; } };
  listeners.get('beforeunload')(unload);
  assert.ok(unload.prevented);
  answer = true;
  click();
  await Promise.resolve();
  assert.deepEqual(navigated, ['http://localhost/admin/forms']);
  const allowed = { preventDefault() { this.prevented = true; } };
  listeners.get('beforeunload')(allowed);
  assert.equal(allowed.prevented, undefined);
  cleanup();
  assert.equal(listeners.size, 0);
});
