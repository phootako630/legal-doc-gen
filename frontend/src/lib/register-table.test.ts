// 起诉登记表按什么值排序：律师先看经办再看指派，进展先看生成再看开始。姓名均为虚构
import { describe, expect, it } from 'vitest';
import type { RegisterEntry } from './register';
import { registerColumns } from './register-table';

function valueOf(id: string, entry: Partial<RegisterEntry>): unknown {
  const column = registerColumns.find((c) => c.id === id);
  if (!column || !('accessorFn' in column)) throw new Error(`没有 ${id} 列`);
  return column.accessorFn(entry as RegisterEntry, 0);
}

describe('排序用的值', () => {
  const assignee = { username: 'jia', name: '虚构甲', active: true };

  it('律师与单元格里写在前面的名字一致，没有的为空', () => {
    expect(valueOf('person', { lawyer: '虚构乙', assignee })).toBe('虚构乙');
    expect(valueOf('person', { lawyer: null, assignee })).toBe('虚构甲');
    expect(valueOf('person', { lawyer: null, assignee: null })).toBeUndefined();
  });

  it('进展取最近一次，还没开始的为空', () => {
    expect(valueOf('progress', { started_at: 1, generated_at: 2 })).toBe(2);
    expect(valueOf('progress', { started_at: 1, generated_at: null })).toBe(1);
    expect(valueOf('progress', { started_at: null, generated_at: null })).toBeUndefined();
  });

  it('状态按处理的先后，不按字母', () => {
    const order = (['ignored', 'not_started', 'in_progress', 'check'] as const).map((status) =>
      valueOf('status', { status }),
    );
    expect(order).toEqual([6, 0, 2, 1]);
  });
});
