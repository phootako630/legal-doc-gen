// 「分给我的起诉要求」的口径测试：先后、状态文字、还没开始的件数。名称、编号均为虚构
import { describe, expect, it } from 'vitest';
import { myStatusLabel, splitEntries, waitingCount, type MyEntry } from './my-entries';
import { STATUS_ORDER } from './register';

const entry = (id: string, status: MyEntry['status'], received_on: string, overdue = false) =>
  ({ id, status, received_on, overdue }) as MyEntry;

describe('分给我的起诉要求', () => {
  const entries = [
    entry('done-old', 'generated', '2026-11-01'),
    entry('doing', 'in_progress', '2026-12-01'),
    entry('new', 'not_started', '2026-12-22'),
    entry('done-new', 'external', '2026-12-10'),
    entry('late', 'not_started', '2026-12-10', true),
    entry('expired', 'expired', '2026-11-05'),
  ];

  it('没开始的最前、先收到的在前；做完的分开放', () => {
    const { unfinished, finished } = splitEntries(entries);
    expect(unfinished.map((e) => e.id)).toEqual(['late', 'new', 'doing', 'expired']);
    expect(finished.map((e) => e.id)).toEqual(['done-new', 'done-old']);
  });

  it('只数还没开始的，另数其中超期的', () => {
    expect(waitingCount(entries)).toEqual({ count: 2, overdue: 1 });
    expect(waitingCount([])).toEqual({ count: 0, overdue: 0 });
  });

  it('要核对的写明在等管理员，其余与登记表一致', () => {
    expect(myStatusLabel('check')).toBe('等管理员核对');
    expect(STATUS_ORDER.map(myStatusLabel)).not.toContain('请核对');
    expect(myStatusLabel('not_started')).toBe('未开始');
  });
});
