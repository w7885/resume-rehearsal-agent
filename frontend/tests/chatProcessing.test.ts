import test from 'node:test';
import assert from 'node:assert/strict';
import { assistantProgress, processingFeedback } from '../src/chatProcessing.ts';

const running = { sending: true, stopping: false, syncing: false };
const task = { id: 'a1', sessionId: 'a', progressMessage: '正在识别已保存图片中的文字。', isStopped: false };

test('progress from another conversation is never presented as the current assistant reply', () => {
  assert.equal(processingFeedback('b', task, running), null);
  assert.equal(processingFeedback('b', task, { ...running, stopping: true }), null);
});

test('image recognition is first-person progress, without claiming completion', () => {
  const view = processingFeedback('a', task, running)!;
  assert.equal(view.text, '我正在识别这张图片中的文字…');
  assert.equal(view.processing, true);
  assert.equal(view.stopDisabled, false);
  assert.equal(processingFeedback('a', task, { ...running, sending: false }), null);
});

test('stop stays busy and cannot be clicked again even after the stream has ended', () => {
  const view = processingFeedback('a', task, { ...running, sending: false, stopping: true })!;
  assert.equal(view.processing, true);
  assert.equal(view.stopDisabled, true);
  assert.equal(view.text, '我正在请求停止处理，请稍候…');
});

test('local stream cancellation never becomes a confirmed backend stop', () => {
  const view = processingFeedback('a', { ...task, isStopped: true }, running)!;
  assert.equal(view.stopDisabled, true);
  assert.equal(view.text, '我正在核对停止结果，已保存内容保持不变…');
});

test('readback and simulation qualifiers stay distinct from processing and completed replies', () => {
  assert.equal(processingFeedback('a', null, { ...running, sending: false, syncing: true })!.processing, false);
  assert.equal(assistantProgress('模拟流程：读取构造材料；未调用模型。'), '模拟流程：读取构造材料；未调用模型…');
  assert.equal(assistantProgress(''), '我正在处理你的材料，请稍候…');
});
