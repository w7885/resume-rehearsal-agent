import { useEffect, useId, useRef, useState } from 'react';
import { Icon } from './ChatIcons';
import { feedbackRequest, jsonBody } from './feedbackApi';
import type { ChatMessage } from './types';
import type { MessageFeedbackState } from './messageFeedback';
import { redactFeedback } from './feedbackPrivacy';

export default function ChatMessageActions({ message, disabled, onQuote, feedback }: {
  message: ChatMessage; disabled: boolean; onQuote: () => void; feedback: MessageFeedbackState;
}) {
  const [open, setOpen] = useState(false);
  const [notice, setNotice] = useState('');
  const [copied, setCopied] = useState(false);
  const feedbackButton = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (!copied) return;
    const timer = setTimeout(() => setCopied(false), 1800);
    return () => clearTimeout(timer);
  }, [copied]);
  async function copy() {
    try { await navigator.clipboard.writeText(message.content); setCopied(true); setNotice('已复制。'); }
    catch { setNotice('复制失败，请选中回复文字后手动复制。'); }
  }
  function close() { setOpen(false); requestAnimationFrame(() => feedbackButton.current?.focus()); }
  function openFeedback() {
    const selected = window.getSelection()?.toString().trim() ?? '';
    if (!feedback.unconfirmed && !feedback.excerpt && selected && selected.length <= 1000 && message.content.includes(selected)) {
      feedback.excerpt = selected;
    }
    setOpen(true);
  }
  return <>
    <span className="cp-message-actions" aria-label="回复操作">
      <button type="button" className="cp-icon-action" aria-label="引用回复" title="引用回复" disabled={disabled} onClick={onQuote}><Icon name="quote" size={17} /><span className="cp-action-tooltip" aria-hidden="true">引用回复</span></button>
      <button type="button" className="cp-icon-action" aria-label="复制回复" title="复制回复" onClick={() => { void copy(); }}><Icon name={copied ? 'check' : 'copy'} size={17} /><span className="cp-action-tooltip" aria-hidden="true">{copied ? '已复制' : '复制回复'}</span></button>
      <button type="button" ref={feedbackButton} className="cp-icon-action" aria-label="反馈回复" title="反馈回复" aria-haspopup="dialog" aria-pressed={feedback.sent} onClick={openFeedback}><Icon name="feedback" size={17} /><span className="cp-action-tooltip" aria-hidden="true">{feedback.sent ? '再次反馈' : '反馈回复'}</span></button>
    </span>
    <span className={notice.startsWith('复制失败') ? 'cp-message-action-error' : 'cp-sr-only'} role="status">{notice}</span>
    {open && <MessageFeedbackDialog feedback={feedback} onClose={close} onSent={() => { setNotice('反馈已提交。'); close(); }} />}
  </>;
}

function MessageFeedbackDialog({ feedback, onClose, onSent }: { feedback: MessageFeedbackState; onClose: () => void; onSent: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const first = useRef<HTMLButtonElement>(null);
  const [rating, setRating] = useState(feedback.rating);
  const [description, setDescription] = useState(feedback.description);
  const [excerpt, setExcerpt] = useState(feedback.excerpt);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const locked = useRef(false);
  const id = useId();
  useEffect(() => { dialog.current?.showModal(); first.current?.focus(); }, []);
  async function submit() {
    if (locked.current || !rating || !description.trim()) return;
    locked.current = true; setBusy(true); setError('');
    try {
      await feedback.submit(payload => feedbackRequest('/api/feedback', '暂时无法提交反馈，请重试。', jsonBody('POST', payload)));
      onSent();
    } catch (cause) { setError(cause instanceof Error ? cause.message : '暂时无法提交反馈，请重试。'); }
    finally { locked.current = false; setBusy(false); }
  }
  return <dialog ref={dialog} className="cp-delete-dialog cp-feedback-dialog" aria-labelledby={`${id}-title`} aria-busy={busy}
    onCancel={event => { event.preventDefault(); if (!locked.current) onClose(); }}>
    <form onSubmit={event => { event.preventDefault(); void submit(); }}>
      <h2 id={`${id}-title`}>这条回复怎么样？</h2>
      <div className="cp-feedback-ratings" role="group" aria-label="选择评价">
        <button ref={first} type="button" disabled={busy} aria-pressed={rating === 'good'} onClick={() => { feedback.rating = 'good'; setRating('good'); }}><Icon name="thumb-up" />有帮助</button>
        <button type="button" disabled={busy} aria-pressed={rating === 'bad'} onClick={() => { feedback.rating = 'bad'; setRating('bad'); }}><Icon name="thumb-down" />有问题</button>
      </div>
      <label htmlFor={`${id}-excerpt`}>问题片段（可选）</label>
      <textarea id={`${id}-excerpt`} maxLength={1000} rows={3} disabled={busy} value={excerpt}
        onChange={event => { feedback.excerpt = event.target.value; setExcerpt(event.target.value); }}
        placeholder="可先选中回复中的片段再打开反馈，或粘贴原文；不默认提交整条回复。" />
      <label htmlFor={`${id}-description`}>具体反馈</label>
      <textarea id={`${id}-description`} required maxLength={2000} rows={4} disabled={busy} value={description} onChange={event => { feedback.description = event.target.value; setDescription(event.target.value); }} placeholder="哪些地方有帮助，或需要改进？" />
      <p className="cp-feedback-help">仅提交下方预览中的片段和说明，管理员可查看，保留 30 天。规则不能识别所有敏感信息，请自行检查。删除会话时可选择同时删除关联反馈。</p>
      <section aria-label="实际提交预览"><strong>实际提交预览</strong><p style={{ whiteSpace: 'pre-wrap' }}>问题片段：{redactFeedback(excerpt.trim()) || '不提交片段'}</p><p style={{ whiteSpace: 'pre-wrap' }}>反馈说明：{redactFeedback(description.trim()) || '尚未填写'}</p></section>
      {error && <p role="alert" className="cp-delete-error">{error}</p>}
      {feedback.unconfirmed && <p className="cp-feedback-help">上次提交结果未确认。原样重试不会重复提交；修改评价或说明将作为新反馈。当前页面内会保留草稿，刷新或退出后不保留。</p>}
      <div className="cp-delete-actions"><button type="button" disabled={busy} onClick={onClose}>取消</button><button type="submit" disabled={busy || !rating || !description.trim()}>{busy ? '正在提交…' : '提交反馈'}</button></div>
    </form>
  </dialog>;
}
