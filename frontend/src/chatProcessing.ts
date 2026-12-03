type ProcessingTask = { id: string; sessionId: string; progressMessage: string; isStopped: boolean };

function progressDescription(message: string): string {
  const text = message.trim();
  if (!text) return '我正在处理你的材料，请稍候。';
  if (text === '正在识别已保存图片中的文字。') return '我正在识别这张图片中的文字。';
  if (text === '联网设置已确认，正在接续已有目标和资料。') return '我已确认联网设置，正在接续已有目标和资料。';
  if (/^(正在|已保留|已保存|已确认)/.test(text)) return `我${text}`;
  // Preserve provider/synthetic qualifiers rather than inventing a different status.
  return text;
}

export function assistantProgress(message: string): string {
  return progressDescription(message).replace(/[。.]$/, '…');
}

export function processingFeedback(sessionId: string, task: ProcessingTask | null,
  state: { sending: boolean; stopping: boolean; syncing: boolean }) {
  if (task?.sessionId === sessionId && (state.sending || state.stopping)) {
    return {
      text: state.stopping ? '我正在请求停止处理，请稍候…'
        : task.isStopped ? '我正在核对停止结果，已保存内容保持不变…' : assistantProgress(task.progressMessage),
      processing: true,
      stopDisabled: state.stopping || task.isStopped,
    };
  }
  if (state.syncing) return { text: '我正在同步已保存的处理结果，请稍候…', processing: false, stopDisabled: true };
  return null;
}
