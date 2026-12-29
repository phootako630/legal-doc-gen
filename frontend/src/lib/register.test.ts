// 起诉登记表的前端口径测试：文字比对、以前月份没完成的、指派、导入时的选择。名称、编号均为虚构
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  assignmentText,
  assigneeChoices,
  assigneeName,
  defaultChoice,
  earlierUnfinished,
  entryValues,
  importItems,
  KEEP_ASSIGNEE,
  needsReassign,
  personLines,
  sameContractCounts,
  newAssigneeText,
  targetLabel,
  textMatches,
  undecidedRows,
  type ImportChoice,
  type ImportRow,
  type EntryValues,
  type RegisterCase,
  type RegisterEntry,
} from './register';

describe('筛选', () => {
  it('文字不计空格、大小写、全角半角', () => {
    expect(textMatches('ＡＨ 9000001', 'ah9000')).toBe(true);
    expect(textMatches('虚构（集团）', '虚构(集')).toBe(true);
    expect(textMatches('AH90\u200b00001', 'AH9000001')).toBe(true);
    expect(textMatches('虚构甲', '乙')).toBe(false);
  });

  it('以前月份没完成的：不含本月的，也不含做完的', () => {
    const entry = (received_on: string, status: RegisterEntry['status']) =>
      ({ received_on, status }) as RegisterEntry;
    const entries = [
      entry('2026-12-01', 'not_started'),
      entry('2026-11-30', 'not_started'),
      entry('2026-11-30', 'expired'),
      entry('2026-10-01', 'generated'),
      entry('2026-10-01', 'external'),
    ];
    expect(earlierUnfinished(entries, '2026-12-23').map((e) => e.status)).toEqual([
      'not_started',
      'expired',
    ]);
  });
});

describe('指派律师', () => {
  const jia = { username: 'jia', name: '虚构甲律师' };
  const left = { username: 'yi', name: '虚构乙律师', active: false };
  const entry = (assignee: RegisterEntry['assignee'], status: RegisterEntry['status']) =>
    ({
      defendant: '虚构甲',
      contract_no: 'AH1',
      received_on: '2026-12-01',
      note: '催过',
      assignee,
      status,
      version: 3,
      acknowledged_at: null,
      awaiting_receipt: false,
    }) as RegisterEntry;

  it('编辑时只带可以改的几项，指派换成账号名', () => {
    const values = { defendant: '虚构甲', contract_no: 'AH1', received_on: '2026-12-01', note: '催过' };
    expect(entryValues(entry(left, 'not_started'))).toEqual({ ...values, assignee: 'yi' });
    expect(entryValues(entry(null, 'not_started'))).toEqual({ ...values, assignee: null });
  });

  it('原来指派的账号已停用，选项里仍有并标明', () => {
    expect(assigneeChoices([jia], left)).toEqual([
      { username: 'yi', name: '虚构乙律师（已停用）' },
      jia,
    ]);
    expect(assigneeChoices([jia], { ...jia, active: true })).toEqual([jia]);
    expect(assigneeChoices([jia], null)).toEqual([jia]);
    expect(assigneeName({ ...jia, active: true })).toBe('虚构甲律师');
  });

  it('律师一列：有人办了写经办律师，指派的是别人或已停用的要写出来', () => {
    const line = (lawyer: string | null, assignee: RegisterEntry['assignee']) =>
      personLines({ ...entry(assignee, 'in_progress'), lawyer }, '2026-12-24');
    const active = { ...jia, active: true };
    expect(line(null, null)).toBeNull();
    expect(line(null, active)).toEqual({ name: '虚构甲律师', detail: '已指派', warn: false });
    expect(line(null, left)).toEqual({ name: '虚构乙律师', detail: '已指派，账号已停用', warn: true });
    expect(line('虚构甲律师', null)).toEqual({ name: '虚构甲律师', detail: '经办', warn: false });
    expect(line('虚构甲律师', active)).toEqual({ name: '虚构甲律师', detail: '经办', warn: false });
    expect(line('虚构丙律师', active)).toEqual({
      name: '虚构丙律师',
      detail: '经办，指派给 虚构甲律师',
      warn: false,
    });
    expect(line('虚构甲律师', left)).toEqual({
      name: '虚构甲律师',
      detail: '经办，指派给 虚构乙律师（已停用）',
      warn: true,
    });
    expect(line('虚构乙律师', left)).toEqual({
      name: '虚构乙律师',
      detail: '经办，账号已停用',
      warn: true,
    });
  });

  it('同名的带着账号名：本人办理写「经办」，同名的另一位办理写明指派给谁', () => {
    const assignee = { username: 'a', name: '虚构丁（a）', active: true };
    const detail = (lawyer: string) =>
      personLines({ ...entry(assignee, 'in_progress'), lawyer }, '2026-12-24')?.detail;
    expect(detail('虚构丁（a）')).toBe('经办');
    expect(detail('虚构丁（b）')).toBe('经办，指派给 虚构丁（a）');
  });

  it('还没人办的，写明指派律师确认收到没有；有人办了就不写', () => {
    const at = Date.parse('2026-12-23T15:20:00+08:00') / 1000;
    const detail = (change: Partial<RegisterEntry>) =>
      personLines(
        { ...entry({ ...jia, active: true }, 'not_started'), lawyer: null, ...change },
        '2026-12-24',
      )?.detail;
    expect(detail({ awaiting_receipt: true })).toBe('已指派，还没确认收到');
    expect(detail({ acknowledged_at: at })).toBe('已确认收到（12月23日 15:20）');
    expect(detail({ status: 'check' })).toBe('已指派');
    expect(detail({ acknowledged_at: at, assignee: left })).toBe('已指派，账号已停用');
    expect(detail({ acknowledged_at: at, lawyer: '虚构甲律师' })).toBe('经办');
  });

  it('指派记录写明从谁到谁', () => {
    const text = (before: string | null, assignee: string | null) =>
      assignmentText({ before, assignee, at: 0, by: null });
    expect(text(null, '虚构甲律师')).toBe('指派给 虚构甲律师');
    expect(text('虚构甲律师', '虚构乙律师')).toBe('从 虚构甲律师 改派给 虚构乙律师');
    expect(text('虚构乙律师', null)).toBe('取消指派，原来是 虚构乙律师');
  });

  it('只提醒改派没完成的', () => {
    const active = { ...jia, active: true };
    const all = [
      entry(left, 'check'),
      entry(left, 'generated'),
      entry(active, 'not_started'),
      entry(null, 'not_started'),
    ];
    expect(needsReassign(all)).toEqual([all[0]]);
  });
});

describe('导入时的选择', () => {
  // 日期写法看今年是哪年，固定住
  beforeEach(() => void vi.useFakeTimers({ now: Date.UTC(2026, 11, 24) }));
  afterEach(() => void vi.useRealTimers());

  const values: EntryValues = {
    defendant: '虚构甲',
    contract_no: 'AH1',
    received_on: '2026-12-01',
    note: '',
    assignee: null,
  };
  const target = { entry_id: 'e1', version: 3, received_on: '2026-11-01', values, changes: [] };
  const row = (n: number, kind: ImportRow['kind']): ImportRow => ({
    row: n,
    kind,
    values: kind === 'error' ? null : values,
    targets: kind === 'update' || kind === 'choose' ? [target] : [],
    message: '',
    can_add: kind === 'add' || kind === 'choose',
    assignee_text: null,
  });
  const rows = [row(2, 'add'), row(3, 'update'), row(4, 'choose'), row(5, 'same'), row(6, 'error')];

  it('日期不同的不替管理员选，其余按默认处理', () => {
    const choices = new Map(rows.map((r) => [r.row, defaultChoice(r)]));
    expect(choices.get(4)).toBeNull();
    expect(importItems(rows, choices, new Map())).toEqual([
      { values },
      { values, entry_id: 'e1', version: 3 },
    ]);
  });

  it('同一天登记过几条的，下拉框里按原来的备注分清', () => {
    const changes = [{ label: '备注', old: '到期款', new: '到期款，已催' }];
    const noted = { ...target, changes, values: { ...values, note: '到期款，已催' } };
    expect(targetLabel(noted, [noted, target])).toBe('更新 11月1日收到的那条（备注：到期款）');
    const kept = { ...target, values: { ...values, note: '质保金' } }; // 表格里备注留空，保留原来的
    expect(targetLabel(kept, [kept, noted])).toBe('更新 11月1日收到的那条（备注：质保金）');
    expect(targetLabel(target, [target, noted])).toBe('更新 11月1日收到的那条（没有备注）');
  });

  it('同一天的几条备注也一样时，再带上原来的被告名称', () => {
    const renamed = { ...target, changes: [{ label: '被告名称', old: '虚构乙', new: '虚构甲' }] };
    const otherDay = { ...target, received_on: '2026-11-02' };
    const all = [target, renamed, otherDay];
    expect(all.map((t) => targetLabel(t, all))).toEqual([
      '更新 11月1日收到的那条（没有备注，被告：虚构甲）',
      '更新 11月1日收到的那条（没有备注，被告：虚构乙）',
      '更新 11月2日收到的那条（没有备注）',
    ]);
  });

  it('律师对不上账号的要先选，不导入的不用选', () => {
    const added = { ...row(2, 'add'), assignee_text: '虚构丙' };
    const kept = { ...target, values: { ...values, assignee: 'yi' } };
    const updated = { ...row(3, 'update'), targets: [kept], assignee_text: '虚构丙' };
    const both = [added, updated];
    const choices = new Map(both.map((r) => [r.row, defaultChoice(r)]));
    expect(undecidedRows(both, choices, new Map())).toBe(2);
    expect(undecidedRows(both, new Map(choices).set(2, { kind: 'skip' }), new Map())).toBe(1);

    const picked = new Map([[2, 'jia'], [3, 'jia']]);
    expect(undecidedRows(both, choices, picked)).toBe(0);
    expect(importItems(both, choices, picked).map((i) => i.values.assignee)).toEqual(['jia', 'jia']);

    // 选了保持原来的：新增的不指派；更新的没有别的要改，不提交
    const keep = new Map([[2, KEEP_ASSIGNEE], [3, KEEP_ASSIGNEE]]);
    expect(importItems(both, choices, keep)).toEqual([{ values }]);
    const noted = { ...kept, changes: [{ label: '备注', old: '', new: '催过' }] };
    expect(importItems([{ ...updated, targets: [noted] }], choices, keep)).toEqual([
      { values: noted.values, entry_id: 'e1', version: 3 },
    ]);
  });

  it('新增且认出律师的，确认前写明指派给谁', () => {
    const lawyers = [{ username: 'jia', name: '虚构甲律师' }];
    const known = (kind: ImportRow['kind']) => ({
      ...row(2, kind),
      values: { ...values, assignee: 'jia' },
    });
    const add: ImportChoice = { kind: 'add' };
    expect(newAssigneeText(known('add'), add, lawyers)).toBe('虚构甲律师');
    expect(newAssigneeText(known('choose'), add, lawyers)).toBe('虚构甲律师');
    expect(newAssigneeText(known('add'), add, [])).toBe('jia'); // 名单里还没有的账号

    expect(newAssigneeText(known('add'), { kind: 'skip' }, lawyers)).toBeNull();
    expect(newAssigneeText(known('choose'), null, lawyers)).toBeNull();
    const update: ImportChoice = { kind: 'update', entryId: 'e1' };
    expect(newAssigneeText(known('update'), update, lawyers)).toBeNull();
    const unclear = { ...row(2, 'add'), assignee_text: '虚构丙' };
    expect(newAssigneeText(unclear, add, lawyers)).toBeNull();
    expect(newAssigneeText(row(2, 'add'), add, lawyers)).toBe('不指派');
  });

  it('按管理员改过的选择提交', () => {
    const choices = new Map<number, ImportChoice>([
      [2, { kind: 'skip' }],
      [3, { kind: 'skip' }],
      [4, { kind: 'add' }],
    ]);
    expect(importItems(rows, choices, new Map())).toEqual([{ values }]);
    choices.set(4, { kind: 'update', entryId: 'e1' });
    expect(importItems(rows, choices, new Map())).toEqual([{ values, entry_id: 'e1', version: 3 }]);
  });
});

describe('未关联登记的案件', () => {
  const cases = (...numbers: string[]) =>
    numbers.map((contract_no, i) => ({ ref: `c${i}`, contract_no }) as RegisterCase);

  it('同一合同有几个案件的写明件数，编号不计空格、大小写、全角半角', () => {
    const counts = sameContractCounts(cases('AH9000001', 'ａｈ 9000001', 'AH9000002'));
    expect([...counts]).toEqual([
      ['c0', 2],
      ['c1', 2],
    ]);
  });

  it('没认出合同编号的几件不算同一合同', () => {
    expect(sameContractCounts(cases('', '', ' ')).size).toBe(0);
  });
});
