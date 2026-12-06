import test from 'node:test';
import assert from 'node:assert/strict';
import { MessageFeedbackStore, type MessageFeedbackPayload } from '../src/messageFeedback.ts';
import { redactFeedback } from '../src/feedbackPrivacy.ts';

test('lost feedback response survives dialog recreation and navigation without duplicate rows', async () => {
  const store = new MessageFeedbackStore();
  const state = store.forMessage('session', 'reply');
  state.rating = 'bad'; state.description = '需要保留个人职责';
  const saved = new Map<string, MessageFeedbackPayload>();
  const submit = async (payload: MessageFeedbackPayload) => {
    saved.set(payload.submissionId, payload);
    if (saved.size === 1 && calls++ === 0) throw new Error('response lost after commit');
    return { id: payload.submissionId };
  };
  let calls = 0;
  await assert.rejects(state.submit(submit));
  store.forMessage('another-session', 'reply');
  const reopened = store.forMessage('session', 'reply');
  assert.equal(reopened, state);
  assert.equal(reopened.description, '需要保留个人职责');
  assert.equal(reopened.unconfirmed, true);
  await reopened.submit(submit);
  assert.equal(saved.size, 1);
  assert.equal(reopened.unconfirmed, false);
  assert.equal(reopened.description, '');
  assert.equal(reopened.sent, true);
});

test('changed content and confirmed subsequent feedback get independent submission IDs', async () => {
  const state = new MessageFeedbackStore().forMessage('session', 'reply');
  const writes: MessageFeedbackPayload[] = [];
  const lost = async (payload: MessageFeedbackPayload) => { writes.push(payload); throw new Error('lost'); };
  state.rating = 'good'; state.description = '具体且清楚';
  await assert.rejects(state.submit(lost));
  state.description = '具体且清楚，需要压缩';
  await assert.rejects(state.submit(lost));
  assert.notEqual(writes[0].submissionId, writes[1].submissionId);
  const confirm = async (payload: MessageFeedbackPayload) => { writes.push(payload); return { id: payload.submissionId }; };
  await state.submit(confirm);
  assert.equal(writes[1].submissionId, writes[2].submissionId);
  state.rating = 'good'; state.description = '具体且清楚，需要压缩';
  await state.submit(confirm);
  assert.notEqual(writes[2].submissionId, writes[3].submissionId);
});

test('double clicks share one request and malformed receipt preserves the attempt', async () => {
  const state = new MessageFeedbackStore().forMessage('session', 'reply');
  state.rating = 'bad'; state.description = '错误引用';
  let calls = 0;
  let id = '';
  const send = async (payload: MessageFeedbackPayload) => { calls++; id = payload.submissionId; return { id: 'wrong' }; };
  const first = state.submit(send), second = state.submit(send);
  assert.equal(first, second);
  await assert.rejects(first, /尚未确认/);
  assert.equal(calls, 1);
  assert.equal(state.unconfirmed, true);
  await state.submit(async payload => { assert.equal(payload.submissionId, id); return { id }; });
});

test('message, conversation and fresh login state stay isolated', async () => {
  const store = new MessageFeedbackStore();
  const first = store.forMessage('s', 'm'); first.rating = 'bad'; first.description = '私有草稿';
  assert.equal(store.forMessage('s', 'other').description, '');
  assert.equal(store.forMessage('other', 'm').description, '');
  assert.equal(new MessageFeedbackStore().forMessage('s', 'm').description, '');
  await assert.rejects(store.forMessage('empty', 'm').submit(async () => assert.fail('must not send')));
});

test('only the masked preview is submitted and changed excerpt is a new attempt', async () => {
  assert.equal(redactFeedback('a+b@example.test / 13800138000 / 11010120000101123X'), '[邮箱] / [手机号] / [身份证号]');
  const state = new MessageFeedbackStore().forMessage('s', 'm');
  state.rating = 'bad'; state.description = '我的邮箱 a+b@example.test'; state.excerpt = '联系 13800138000';
  const writes: MessageFeedbackPayload[] = [];
  const send = async (payload: MessageFeedbackPayload) => { writes.push(payload); throw new Error('unknown'); };
  await assert.rejects(state.submit(send));
  assert.equal(writes[0].description, '我的邮箱 [邮箱]');
  assert.equal(writes[0].messageContext.excerpt, '联系 [手机号]');
  assert.doesNotMatch(JSON.stringify(writes[0]), /13800138000|example\.test/);
  state.excerpt = '另一个问题片段';
  await assert.rejects(state.submit(send));
  assert.notEqual(writes[0].submissionId, writes[1].submissionId);
});
