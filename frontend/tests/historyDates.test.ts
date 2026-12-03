import { test } from 'node:test';
import assert from 'node:assert/strict';
import { groupSessionsByDate } from '../src/historyDates.ts';

const entry = (id: string, date: Date) => ({ id, updatedAt: date.toISOString() });

test('local calendar boundaries create non-overlapping groups and preserve newest-first order', () => {
  const now = new Date(2026, 11, 3, 0, 5);
  const items = [
    entry('week-end', new Date(2026, 10, 27, 12)),
    entry('today', new Date(2026, 11, 3, 0, 1)),
    entry('month-start', new Date(2026, 10, 26, 12)),
    entry('yesterday', new Date(2026, 11, 2, 23, 59)),
    entry('week-start', new Date(2026, 11, 1, 12)),
    entry('month-end', new Date(2026, 10, 4, 12)),
    entry('older', new Date(2026, 10, 3, 12)),
    entry('previous-year', new Date(2025, 11, 31, 12)),
  ];
  const before = structuredClone(items);
  assert.deepEqual(groupSessionsByDate(items, now).map(g => [g.label, g.sessions.map(s => s.id)]), [
    ['今天', ['today']], ['昨天', ['yesterday']], ['7天内', ['week-start', 'week-end']],
    ['30天内', ['month-start', 'month-end']], ['2026年11月', ['older']], ['2025年12月', ['previous-year']],
  ]);
  assert.deepEqual(items, before);
});

test('empty groups are omitted and invalid dates remain visible at the end', () => {
  assert.deepEqual(groupSessionsByDate([]), []);
  const groups = groupSessionsByDate([{ id: 'bad', updatedAt: 'invalid' }, entry('old', new Date(2020, 0, 1))], new Date(2026, 11, 3));
  assert.deepEqual(groups.map(g => g.label), ['2020年1月', '日期未知']);
  assert.equal(groups[1].sessions[0].id, 'bad');
});

test('crossing midnight and updating a session move it to the correct group', () => {
  const item = entry('same', new Date(2026, 11, 2, 23, 59));
  assert.equal(groupSessionsByDate([item], new Date(2026, 11, 2, 23, 59))[0].key, 'today');
  assert.equal(groupSessionsByDate([item], new Date(2026, 11, 3, 0, 5))[0].key, 'yesterday');
  assert.equal(groupSessionsByDate([{ ...item, updatedAt: new Date(2026, 11, 3, 0, 4).toISOString() }], new Date(2026, 11, 3, 0, 5))[0].key, 'today');
});

test('daylight-saving changes do not turn yesterday into today', () => {
  const previous = process.env.TZ;
  try {
    process.env.TZ = 'America/New_York';
    const now = new Date(2026, 2, 9, 0, 5);
    assert.equal(groupSessionsByDate([entry('yesterday', new Date(2026, 2, 8, 0, 10))], now)[0].key, 'yesterday');
  } finally {
    if (previous === undefined) delete process.env.TZ; else process.env.TZ = previous;
  }
});
