import assert from 'node:assert/strict';
import test from 'node:test';
import { LANGS, bcp } from '../src/languages.js';
import { preferredLanguage, supportedLanguage, translate } from '../src/siteLanguage.js';
import translations from '../src/siteTranslations.json' with { type: 'json' };

test('a saved supported language wins; everyone else starts in English', () => {
  assert.equal(preferredLanguage('ta-IN'), 'ta-IN');
  assert.equal(preferredLanguage('invalid'), 'en-IN');
  assert.equal(preferredLanguage('ml-IN'), 'en-IN', 'translated but not on offer');
  assert.equal(preferredLanguage(null), 'en-IN');
  assert.equal(supportedLanguage('not-a-language'), false);
});

test('each portal language has complete nonempty translations and valid browser locale', () => {
  const keys = Object.keys(translations['hi-IN']).sort();
  assert.ok(keys.length >= 230);
  for (const { code } of LANGS) {
    assert.doesNotThrow(() => new Intl.DateTimeFormat(bcp(code)));
    if (['en-IN', 'te-IN'].includes(code)) continue;
    assert.deepEqual(Object.keys(translations[code]).sort(), keys, code);
    for (const key of keys) assert.ok(typeof translations[code][key] === 'string' && translations[code][key].trim(), `${code}: ${key}`);
    assert.notEqual(translate(code, 'Choose your language'), 'Choose your language', code);
    assert.notEqual(translate(code, 'Home'), 'Home', code);
  }
});

test('English and existing Telugu copy are preserved; unknown published content stays readable', () => {
  assert.equal(translate('en-IN', 'Home', 'హోమ్'), 'Home');
  assert.equal(translate('te-IN', 'Home', 'హోమ్'), 'హోమ్');
  assert.equal(translate('hi-IN', 'Office notice with no translation'), 'Office notice with no translation');
  assert.equal(translate('te-IN', 'Original'), 'Original');
  assert.equal(translate('unsupported', 'Home'), 'Home');
});
