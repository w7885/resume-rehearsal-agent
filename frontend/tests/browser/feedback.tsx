// Isolated component fixture. No account, model, or real backend calls.
import { createRoot } from 'react-dom/client';
import { useState } from 'react';
import ChatMessageActions from '../../src/ChatMessageActions';
import { MessageFeedbackStore } from '../../src/messageFeedback';
import { configureTransport } from '../../src/authTransport';
import type { ChatMessage } from '../../src/types';
import type { ChatSession } from '../../src/types';
import { DeleteSessionDialog } from '../../src/ChatSessionActions';
import '../../src/styles.css';

configureTransport('', () => {}, true, false);
const message: ChatMessage = {
  messageId: 'synthetic-message', sessionId: 'synthetic-session', role: 'assistant',
  content: '构造回复。联系 synthetic@example.com，电话 13800138000。',
  kind: 'message', sequence: 1, createdAt: '2026-12-06T00:00:00Z',
  inputChannel: 'chat', historical: false, attachments: [],
};
const feedback = new MessageFeedbackStore().forMessage(message.sessionId, message.messageId);
function Fixture() {
  const [deleting, setDeleting] = useState(false);
  const [locked, setLocked] = useState(false);
  const [choice, setChoice] = useState('');
  const session = { sessionId: message.sessionId, title: '构造会话' } as ChatSession;
  return <main style={{ padding: 24 }}><p>{message.content}</p>
    <ChatMessageActions message={message} disabled={false} onQuote={() => {}} feedback={feedback} />
    <button onClick={() => setDeleting(true)}>测试删除选项</button>
    {deleting && <DeleteSessionDialog session={session} busy={false} feedbackLocked={locked}
      error={locked ? '构造的未知结果，请重试' : ''} onCancel={() => setDeleting(false)}
      onConfirm={value => { setChoice(String(value)); setLocked(true); }} />}
    <output aria-label="构造删除请求选项">{choice}</output>
  </main>;
}
createRoot(document.getElementById('root')!).render(<Fixture />);
