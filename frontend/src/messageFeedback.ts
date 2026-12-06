export type FeedbackRating = 'good' | 'bad';
export type MessageFeedbackPayload = {
  submissionId: string; category: 'suggestion'; description: string;
  messageContext: { sessionId: string; messageId: string; rating: FeedbackRating; excerpt: string };
};

/** Page-owned state survives dialog/message unmounts, but never crosses login sessions. */
export class MessageFeedbackState {
  rating: FeedbackRating | null = null;
  description = '';
  excerpt = '';
  sent = false;
  private attempt?: { signature: string; payload: MessageFeedbackPayload };
  private running?: Promise<void>;
  private readonly sessionId: string;
  private readonly messageId: string;

  constructor(sessionId: string, messageId: string) {
    this.sessionId = sessionId; this.messageId = messageId;
  }

  get unconfirmed() { return !!this.attempt; }

  submit(send: (payload: MessageFeedbackPayload) => Promise<unknown>): Promise<void> {
    if (this.running) return this.running;
    const description = redactFeedback(this.description.trim());
    const excerpt = redactFeedback(this.excerpt.trim());
    if (!this.rating || !description) return Promise.reject(new Error('请选择评价并填写具体反馈。'));
    const signature = JSON.stringify([this.rating, description, excerpt]);
    if (this.attempt?.signature !== signature) {
      this.attempt = { signature, payload: {
        submissionId: crypto.randomUUID(), category: 'suggestion', description,
        messageContext: { sessionId: this.sessionId, messageId: this.messageId, rating: this.rating, excerpt },
      } };
    }
    const payload = this.attempt.payload;
    const work = Promise.resolve().then(() => send(payload)).then(result => {
      if (!result || typeof result !== 'object' || !('id' in result) || result.id !== payload.submissionId) {
        throw new Error('反馈结果尚未确认，请保留内容后重试。');
      }
      this.attempt = undefined;
      this.rating = null; this.description = ''; this.excerpt = ''; this.sent = true;
    });
    this.running = work;
    void work.finally(() => { this.running = undefined; }).catch(() => {});
    return work;
  }
}

export class MessageFeedbackStore {
  private readonly entries = new Map<string, MessageFeedbackState>();
  forMessage(sessionId: string, messageId: string) {
    const key = JSON.stringify([sessionId, messageId]);
    let entry = this.entries.get(key);
    if (!entry) { entry = new MessageFeedbackState(sessionId, messageId); this.entries.set(key, entry); }
    return entry;
  }
}
import { redactFeedback } from './feedbackPrivacy.ts';
