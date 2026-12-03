export type HistoryDateGroup<T> = { key: string; label: string; sessions: T[] };

// Compare local calendar dates, not elapsed hours (including daylight-saving days).
const calendarDay = (date: Date) => Date.UTC(date.getFullYear(), date.getMonth(), date.getDate()) / 86400000;

export function groupSessionsByDate<T extends { updatedAt: string }>(sessions: readonly T[], now = new Date()): HistoryDateGroup<T>[] {
  const groups = new Map<string, HistoryDateGroup<T> & { order: number }>();
  const ordered = sessions.map(session => ({ session, time: Date.parse(session.updatedAt) }))
    .sort((a, b) => (Number.isFinite(b.time) ? b.time : -Infinity) - (Number.isFinite(a.time) ? a.time : -Infinity));
  for (const { session, time } of ordered) {
    const date = new Date(time);
    const days = calendarDay(now) - calendarDay(date);
    let key: string, label: string, order: number;
    if (!Number.isFinite(time) || days < 0) {
      key = 'unknown'; label = '日期未知'; order = 5;
    } else if (days === 0) {
      key = 'today'; label = '今天'; order = 0;
    } else if (days === 1) {
      key = 'yesterday'; label = '昨天'; order = 1;
    } else if (days < 7) {
      key = 'week'; label = '7天内'; order = 2;
    } else if (days < 30) {
      key = 'month'; label = '30天内'; order = 3;
    } else {
      key = `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}`;
      label = `${date.getFullYear()}年${date.getMonth() + 1}月`; order = 4;
    }
    if (!groups.has(key)) groups.set(key, { key, label, order, sessions: [] });
    groups.get(key)!.sessions.push(session);
  }
  return [...groups.values()].sort((a, b) => a.order - b.order || b.key.localeCompare(a.key))
    .map(({ key, label, sessions: items }) => ({ key, label, sessions: items }));
}
