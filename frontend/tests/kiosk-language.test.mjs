import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import test from 'node:test';
import { LANGS, guideFor } from '../src/languages.js';
import translations from '../src/siteTranslations.json' with { type: 'json' };
import { translate } from '../src/siteLanguage.js';

const { parse } = createRequire(import.meta.url)('@babel/parser');
const pairs = new Map();
function walk(node) {
  if (!node || typeof node !== 'object') return;
  if (node.type === 'CallExpression' && ['t', 'T'].includes(node.callee?.name)) {
    assert.equal(node.arguments[0]?.type, 'StringLiteral', 'Kiosk copy uses stable keys, not dynamic sentences');
    assert.equal(node.arguments[1]?.type, 'StringLiteral', 'Kiosk copy includes Telugu');
    pairs.set(node.arguments[0].value, node.arguments[1].value);
  }
  Object.values(node).forEach(v => Array.isArray(v) ? v.forEach(walk) : v && typeof v === 'object' && walk(v));
}
for (const file of ['App.jsx', 'components/DoneActions.jsx', 'components/VerifySheet.jsx']) {
  walk(parse(readFileSync(new URL('../src/' + file, import.meta.url), 'utf8'), { sourceType: 'module', plugins: ['jsx'] }));
}
const placeholders = (text) => (text.match(/\{[^{}]+\}/g) || []).sort();

test('every kiosk control, verification action and screen-reader label has all eleven languages', () => {
  assert.ok(pairs.size > 40);
  for (const { code } of LANGS) {
    for (const [en, te] of pairs) {
      const value = translate(code, en, te);
      assert.ok(value.trim(), `${code}: ${en}`);
      assert.deepEqual(placeholders(value), placeholders(en), `${code}: ${en}`);
      if (code !== 'en-IN') {
        assert.notEqual(value, en, `${code}: ${en}`);
        if (code !== 'te-IN') assert.ok(translations[code][en], `${code}: ${en}`);
      }
    }
  }
});

test('guidance never falls back to English for a supported non-English language', () => {
  const english = guideFor('en-IN');
  for (const { code } of LANGS.filter(({ code }) => code !== 'en-IN')) {
    const guide = guideFor(code);
    assert.deepEqual(Object.keys(guide), Object.keys(english));
    for (const [key, value] of Object.entries(guide)) assert.notEqual(value, english[key], `${code}: ${key}`);
  }
  assert.deepEqual(guideFor('unsupported'), english);
});
