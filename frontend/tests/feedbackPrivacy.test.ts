import test from 'node:test';
import assert from 'node:assert/strict';
import { redactFeedback } from '../src/feedbackPrivacy.ts';

test('redacts email, phone and id in feedback while keeping ordinary text', () => {
  const input = '邮箱 a.b+c@example.com，手机 +86 13900139000，身份证 11010120000101123x，订单 12345678';
  assert.equal(redactFeedback(input), '邮箱 [邮箱]，手机 [手机号]，身份证 [身份证号]，订单 12345678');
});

test('redaction is idempotent and leaves already-redacted text unchanged', () => {
  const value = '联系 [手机号]，订单 12345678';
  assert.equal(redactFeedback(value), value);
  assert.equal(redactFeedback(redactFeedback(value)), value);
});
