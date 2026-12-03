import { useEffect, useId, useRef, useState } from 'react';
import { Icon } from './ChatIcons';
import { feedbackRequest, jsonBody } from './feedbackApi';
import type { ChatMessage } from './types';

export default function ChatMessageActions({ message, disabled, onQuote }: {
  message: ChatMessage; disabled: boolean; onQuote: () => void;
}) {
  const [open, setOpen] = useState(false);
  const [notice, setNotice] = useState('');
  const [sent, setSent] = useState(false);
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
  return <>
    <span className="cp-message-actions" aria-label="回复操作">
      <button type="button" className="cp-icon-action" aria-label="引用回复" title="引用回复" disabled={disabled} onClick={onQuote}><Icon name="quote" size={17} /><span className="cp-action-tooltip" aria-hidden="true">引用回复</span></button>
      <button type="button" className="cp-icon-action" aria-label="复制回复" title="复制回复" onClick={() => { void copy(); }}><Icon name={copied ? 'check' : 'copy'} size={17} /><span className="cp-action-tooltip" aria-hidden="true">{copied ? '已复制' : '复制回复'}</span></button>
      <button type="button" ref={feedbackButton} className="cp-icon-action" aria-label="反馈回复" title="反馈回复" aria-haspopup="dialog" aria-pressed={sent} onClick={() => setOpen(true)}><Icon name="feedback" size={17} /><span className="cp-action-tooltip" aria-hidden="true">{sent ? '再次反馈' : '反馈回复'}</span></button>
    </span>
    <span className={notice.startsWith('复制失败') ? 'cp-message-action-error' : 'cp-sr-only'} role="status">{notice}</span>
    {open && <MessageFeedbackDialog message={message} onClose={close} onSent={() => { setSent(true); setNotice('反馈已提交。'); close(); }} />}
  </>;
}

function MessageFeedbackDialog({ message, onClose, onSent }: { message: ChatMessage; onClose: () => void; onSent: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const first = useRef<HTMLButtonElement>(null);
  const [rating, setRating] = useState<'good' | 'bad' | null>(null);
  const [description, setDescription] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const locked = useRef(false);
  const attempt = useRef<{ signature: string; id: string } | null>(null);
  const id = useId();
  useEffect(() => { dialog.current?.showModal(); first.current?.focus(); }, []);
  async function submit() {
    if (locked.current || !rating || !description.trim()) return;
    locked.current = true; setBusy(true); setError('');
    const text = description.trim();
    const signature = JSON.stringify([rating,text]);
    if (attempt.current?.signature !== signature) attempt.current = { signature, id: crypto.randomUUID() };
    try {
      await feedbackRequest('/api/feedback', '暂时无法提交反馈，请重试。', jsonBody('POST', {
        submissionId: attempt.current.id, category: 'suggestion', description: text,
        messageContext: { sessionId: message.sessionId, messageId: message.messageId, rating },
      }));
      onSent();
    } catch (cause) { setError(cause instanceof Error ? cause.message : '暂时无法提交反馈，请重试。'); }
    finally { locked.current = false; setBusy(false); }
  }
  return <dialog ref={dialog} className="cp-delete-dialog cp-feedback-dialog" aria-labelledby={`${id}-title`} aria-busy={busy}
    onCancel={event => { event.preventDefault(); if (!locked.current) onClose(); }}>
    <form onSubmit={event => { event.preventDefault(); void submit(); }}>
      <h2 id={`${id}-title`}>这条回复怎么样？</h2>
      <div className="cp-feedback-ratings" role="group" aria-label="选择评价">
        <button ref={first} type="button" disabled={busy} aria-pressed={rating === 'good'} onClick={() => setRating('good')}><Icon name="thumb-up" />有帮助</button>
        <button type="button" disabled={busy} aria-pressed={rating === 'bad'} onClick={() => setRating('bad')}><Icon name="thumb-down" />有问题</button>
      </div>
      <label htmlFor={`${id}-description`}>具体反馈</label>
      <textarea id={`${id}-description`} required maxLength={2000} rows={4} disabled={busy} value={description} onChange={event => setDescription(event.target.value)} placeholder="哪些地方有帮助，或需要改进？" />
      <p className="cp-feedback-help">将提交你的评价、说明及这条回复，供团队改进产品。</p>
      {error && <p role="alert" className="cp-delete-error">{error}</p>}
      <div className="cp-delete-actions"><button type="button" disabled={busy} onClick={onClose}>取消</button><button type="submit" disabled={busy || !rating || !description.trim()}>{busy ? '正在提交…' : '提交反馈'}</button></div>
    </form>
  </dialog>;
}
