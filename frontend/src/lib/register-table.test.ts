// 起诉登记表筛选选项的口径测试：指派律师按账号，同名、已停用的分得清。姓名均为虚构
import { describe, expect, it } from 'vitest';
import type { RegisterEntry } from './register';
import { NO_LAWYER, peopleOptions } from './register-table';

const entry = (assignee: RegisterEntry['assignee'], lawyer: string | null) =>
  ({ assignee, lawyer }) as RegisterEntry;

describe('指派律师、经办律师的筛选选项', () => {
  it('只列表里出现过的，每人一项，空着的在最后', () => {
    const jia = { username: 'jia', name: '虚构甲', active: true };
    const yi = { username: 'yi', name: '虚构乙', active: false };
    const options = peopleOptions([entry(yi, '虚构甲'), entry(jia, null), entry(jia, '虚构甲')]);
    expect(options.assignee).toEqual([
      { value: 'jia', label: '虚构甲' },
      { value: 'yi', label: '虚构乙（已停用）' },
      { value: NO_LAWYER, label: '（没指派）' },
    ]);
    expect(options.lawyer).toEqual([
      { value: '虚构甲', label: '虚构甲' },
      { value: NO_LAWYER, label: '（还没有）' },
    ]);
  });
});
