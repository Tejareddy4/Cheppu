import assert from 'node:assert/strict';
import test from 'node:test';
import { WHATSAPP_TEMPLATES, formatSelection, parseWhatsAppText } from '../src/whatsappTemplates.js';

test('team templates include complete English, Telugu and Hindi copy with consistent emphasis', () => {
  assert.equal(new Set(WHATSAPP_TEMPLATES.map(({ id }) => id)).size, 4);
  for (const template of WHATSAPP_TEMPLATES) {
    for (const lang of ['en-IN', 'te-IN', 'hi-IN']) {
      const text = template.variants[lang];
      assert.ok(text && !/[{}]/.test(text), `${template.id}/${lang} must have no unresolved placeholders`);
      const lines = parseWhatsAppText(text);
      assert.equal(lines[0].tokens[0].type, 'bold');
      assert.equal(lines.at(-1).tokens[0].type, 'italic');
    }
  }
});

test('preview preserves blank lines and distinguishes bullets and numbered choices', () => {
  const lines = parseWhatsAppText('*Cheppu*\r\n\r\n- Bring *copies*\n1. _Continue_\n2. Go back');
  assert.deepEqual(lines, [
    { type: 'line', tokens: [{ type: 'bold', text: 'Cheppu' }] },
    { type: 'line', tokens: [] },
    { type: 'bullet', tokens: [{ type: 'text', text: 'Bring ' }, { type: 'bold', text: 'copies' }] },
    { type: 'number', number: 1, tokens: [{ type: 'italic', text: 'Continue' }] },
    { type: 'number', number: 2, tokens: [{ type: 'text', text: 'Go back' }] },
  ]);
});

test('HTML, URLs, unmatched markup and identifiers remain plain text', () => {
  const text = '<img src=x onerror=alert(1)> https://example.test field_name_here *unfinished';
  assert.deepEqual(parseWhatsAppText(text), [{ type: 'line', tokens: [{ type: 'text', text }] }]);
  assert.deepEqual(parseWhatsAppText('*<script>alert(1)</script>*')[0].tokens,
    [{ type: 'bold', text: '<script>alert(1)</script>' }]);
});

test('inline formatting wraps selected words and leaves the cursor inside empty markers', () => {
  assert.deepEqual(formatSelection('Hello citizen', 6, 13, 'bold'), { text: 'Hello *citizen*', start: 7, end: 14 });
  assert.deepEqual(formatSelection('Hello', 5, 5, 'italic'), { text: 'Hello__', start: 6, end: 6 });
  assert.deepEqual(formatSelection('తెలుగు మాట', 0, 6, 'bold'), { text: '*తెలుగు* మాట', start: 1, end: 7 });
});

test('bullet formatting affects selected lines only and does not duplicate existing bullets', () => {
  const text = 'Heading\nFirst\nSecond\nFooter';
  const result = formatSelection(text, 10, 21, 'list');
  assert.equal(result.text, 'Heading\n- First\n- Second\nFooter');
  assert.equal(result.text.slice(result.start, result.end), '- First\n- Second');
  assert.equal(formatSelection('- First\nSecond', 0, 14, 'list').text, '- First\n- Second');
  assert.deepEqual(formatSelection('', 0, 0, 'list'), { text: '- ', start: 0, end: 2 });
  assert.equal(formatSelection('\nBody', 0, 0, 'list').text, '- \nBody');
});
