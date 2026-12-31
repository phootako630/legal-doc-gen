// 批量登记的测试：按文件名列出、重复与上限、日期和指派、哪几条不能保存。名称、编号均为虚构
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { RegisterEntry } from './register';
import { defendantIndex } from './same-defendant';
import {
  addBlank,
  addFiles,
  assignChecked,
  BATCH_MAX,
  batchItems,
  changeDay,
  changeRow,
  rowIssues,
  sameDefendantHints,
  savedText,
  type BatchRow,
} from './register-batch';

const DAY = '2026-12-29';
const file = (name: string, size = 1) => ({ name, size, lastModified: 0 });
const A = file('AH9000001南京虚构置业有限公司诉讼审批表.pdf');
const B = file('AH9000002苏州虚构置业有限公司诉讼审批表.pdf');
const rowsOf = (...files: ReturnType<typeof file>[]) => addFiles([], files, DAY).rows;
const lawyers = [{ username: 'jia', name: '虚构甲律师' }];
const entry = (contract_no: string, received_on: string) =>
  ({ id: `${contract_no}/${received_on}`, contract_no, received_on }) as RegisterEntry;
const issues = (rows: BatchRow[], entries: RegisterEntry[] = []) =>
  rowIssues(rows, entries, lawyers);

describe('选附件', () => {
  it('一个文件一条，认不出的留空、要补填', () => {
    const rows = rowsOf(A, file('扫描件.pdf'));
    expect(rows.map((r) => [r.contract_no, r.defendant, r.received_on])).toEqual([
      ['AH9000001', '南京虚构置业有限公司', DAY],
      ['', '', DAY],
    ]);
    expect(issues(rows).map((i) => [i.noNumber, i.noDefendant, i.blocked])).toEqual([
      [false, false, false],
      [true, true, true],
    ]);
  });

  it('再选一次同一个文件不重复添加；只是同名的照样添加', () => {
    const again = addFiles(rowsOf(A), [A, B], DAY);
    expect(again.rows).toHaveLength(2);
    expect(again.hint).toBe('1 个文件已经在列表里，没有重复添加。');
    expect(addFiles(rowsOf(file('审批表.pdf')), [file('审批表.pdf', 2)], DAY).rows).toHaveLength(2);
  });

  it('超过上限的不加，说明还有几个；上限与后端一致', () => {
    const many = Array.from({ length: BATCH_MAX + 3 }, (_, i) => file(`${i}.pdf`));
    const { rows, hint } = addFiles([], many, DAY);
    expect(rows).toHaveLength(BATCH_MAX);
    expect(hint).toContain('还有 3 个文件没有添加');
    expect(addBlank(rows, DAY)).toHaveLength(BATCH_MAX);
    const router = join(__dirname, '../../../backend/app/routers/register.py');
    expect(readFileSync(router, 'utf8')).toMatch(new RegExp(`^_BATCH_MAX = ${BATCH_MAX}$`, 'm'));
  });

  it('删掉一条再加，不与留下的混淆', () => {
    const rows = rowsOf(A, B).slice(1);
    const keys = addBlank(rows, DAY).map((r) => r.key);
    expect(new Set(keys).size).toBe(2);
  });
});

describe('日期与指派', () => {
  const days = (rows: BatchRow[]) => rows.map((r) => r.received_on);

  it('改统一的日期，单独改过的不跟着变，中途两者相同过也不变', () => {
    const [a, b] = rowsOf(A, B);
    const rows = changeDay(changeRow([a, b], b.key, { received_on: '2026-12-20' }), '2026-12-20');
    expect(days(rows)).toEqual(['2026-12-20', '2026-12-20']);
    expect(days(changeDay(rows, '2026-12-21'))).toEqual(['2026-12-21', '2026-12-20']);
  });

  it('单独点选了与统一相同的日期，也算单独改过', () => {
    const [a, b] = rowsOf(A, B);
    const rows = changeRow([a, b], b.key, { received_on: DAY });
    expect(days(changeDay(rows, '2026-12-28'))).toEqual(['2026-12-28', DAY]);
  });

  it('改过日期以后再加的几条，照常跟着统一的日期变', () => {
    const [a] = rowsOf(A);
    const rows = changeRow([a], a.key, { received_on: '2026-12-20', defendant: '虚构乙公司' });
    const more = addBlank(addFiles(rows, [B], '2026-12-28').rows, '2026-12-28');
    const edited = changeRow(more, more[1].key, { defendant: '虚构丙公司' });
    expect(days(changeDay(edited, '2026-12-27'))).toEqual([
      '2026-12-20',
      '2026-12-27',
      '2026-12-27',
    ]);
  });

  it('只指派勾选的，指派后取消勾选', () => {
    const [a, b] = rowsOf(A, B);
    const rows = assignChecked([{ ...a, checked: true }, b], 'jia');
    expect(rows.map((r) => [r.assignee, r.checked])).toEqual([
      ['jia', false],
      [null, false],
    ]);
  });

  it('选好的律师账号停用了，要重新选', () => {
    const [a] = rowsOf(A);
    expect(issues([{ ...a, assignee: 'yi' }])[0]).toMatchObject({ inactive: true, blocked: true });
  });
});

describe('合同编号重复', () => {
  // 不是今年的日期会带年份：固定在 DAY 那天，跨年后照样通过
  beforeEach(() => void vi.useFakeTimers({ now: Date.parse(DAY) }));
  afterEach(() => void vi.useRealTimers());

  const OLD = entry('AH9000001', '2026-12-20');
  const NEW = entry('AH9000001', '2026-12-28');
  /** 在页面上勾选「再次要求起诉，仍然登记」 */
  const confirm = (rows: BatchRow[], index: number, entries: RegisterEntry[] = []) => {
    const { repeat } = issues(rows, entries)[index];
    return changeRow(rows, rows[index].key, { confirmedDuplicates: repeat?.found ?? null });
  };
  const sent = (rows: BatchRow[], entries: RegisterEntry[] = []) =>
    batchItems(rows, entries).map((i) => i.confirmed_duplicates);
  // 收到日期不是今年的会带上年份：固定「今天」，跨年后结果不变
  beforeEach(() => void vi.useFakeTimers({ now: Date.UTC(2026, 11, 29) }));
  afterEach(() => void vi.useRealTimers());

  it('登记过的写明收到日期，不计空格、大小写、全角半角；确认后可以保存', () => {
    const rows = rowsOf(A);
    // 同一天登记过两条，日期只写一次
    const entries = [entry('ａｈ 9000001', '2026-12-20'), entry('AH9000001', '2026-12-20')];
    const [before] = issues(rows, entries);
    expect(before.repeat?.text).toBe('已登记过（12月20日收到）');
    expect(before.blocked).toBe(true);
    const confirmed = confirm(rows, 0, entries);
    expect(issues(confirmed, entries)[0].blocked).toBe(false);
    expect(sent(confirmed, entries)).toEqual([entries.map((e) => e.id)]);
  });

  it('同一批里只问后面的一条；也登记过的，两处都写出来', () => {
    const [a, b] = rowsOf(A, B);
    const rows = changeRow([a, b], b.key, { contract_no: 'ah9000001' });
    const texts = (entries: RegisterEntry[]) => issues(rows, entries).map((i) => i.repeat?.text);
    expect(texts([])).toEqual([undefined, '与第 1 条编号相同']);
    expect(texts([OLD])).toEqual([
      '已登记过（12月20日收到）',
      '已登记过（12月20日收到），与第 1 条编号相同',
    ]);
  });

  it('确认后又换了编号，要重新确认；改别的不用', () => {
    const rows = confirm(rowsOf(A), 0, [OLD]);
    const { key } = rows[0];
    expect(sent(changeRow(rows, key, { defendant: '虚构乙公司' }), [OLD])).toEqual([[OLD.id]]);
    const changed = changeRow(rows, key, { contract_no: 'AH9000009' });
    expect(sent(changeRow(changed, key, { contract_no: 'AH9000001' }), [OLD])).toEqual([null]);
  });

  describe('确认只对当时看到的重复有效', () => {
    /** 几条编号相同，除第 1 条外都确认过 */
    const same = (count: number) => {
      const rows = rowsOf(...Array.from({ length: count }, (_, i) => file(A.name, i)));
      return rows.reduce((all, _, i) => (i > 0 ? confirm(all, i) : all), rows);
    };

    it('确认后别人又登记了一条：要重新确认，再勾选后两条都算', () => {
      const rows = confirm(rowsOf(A), 0, [OLD]);
      const [again] = issues(rows, [OLD, NEW]);
      expect([again.repeat?.confirmed, again.blocked]).toEqual([false, true]);
      expect(sent(rows, [OLD, NEW])).toEqual([null]);
      expect(sent(confirm(rows, 0, [OLD, NEW]), [OLD, NEW])).toEqual([[OLD.id, NEW.id]]);
    });

    it('确认过的那条被删了，不再重复；又有人登记，要重新确认', () => {
      const rows = confirm(rowsOf(A), 0, [OLD]);
      expect(issues(rows)[0]).toMatchObject({ repeat: null, blocked: false });
      expect(sent(rows)).toEqual([null]);
      expect(issues(rows, [NEW])[0].blocked).toBe(true);
    });

    it('同一批重复的确认过，登记表里又出现同一编号，要重新确认', () => {
      const rows = same(2);
      expect(issues(rows)[1].blocked).toBe(false);
      expect(sent(rows)).toEqual([null, []]);
      expect(issues(rows, [NEW])[1].blocked).toBe(true);
      expect(sent(rows, [NEW])).toEqual([null, null]);
    });

    it('移除前一条，不再重复；别人抢先登记同一编号，要重新确认', () => {
      const rows = same(2).slice(1);
      expect(sent(rows)).toEqual([null]);
      expect(issues(rows, [NEW])[0].blocked).toBe(true);
    });

    it.each(['AH9000009', ''])('前一条的编号改成「%s」，不再重复', (contract_no) => {
      const rows = same(2);
      const changed = changeRow(rows, rows[0].key, { contract_no });
      expect(issues(changed)[1].repeat).toBeNull();
      expect(sent(changed)).toEqual([null, null]);
      expect(issues(changed, [NEW])[1].blocked).toBe(true);
    });

    it('三条同编号，移除第 1 条：剩下的第 2 条仍是确认过的', () => {
      const rows = same(3).slice(1);
      expect(issues(rows).map((i) => i.repeat?.confirmed)).toEqual([undefined, true]);
      expect(sent(rows)).toEqual([null, []]);
    });
  });

  it('没填编号的几条不算重复', () => {
    const rows = addBlank(addBlank([], DAY), DAY);
    expect(issues(rows).map((i) => i.repeat)).toEqual([null, null]);
  });
});

it.each([
  [3, 0, '已登记 3 条。'],
  [3, 1, '已登记 3 条。其中 1 条的收到日期不在现在看的月份，切换月份可以看到。'],
  [3, 3, '已登记 3 条。收到日期不在现在看的月份，切换月份可以看到。'],
])('保存后的说明：%i 条、%i 条在别的月份', (added, elsewhere, text) => {
  expect(savedText(added, elsewhere)).toBe(text);
});

describe('同一被告的提示', () => {
  const NAME = '南京虚构置业有限公司';
  const saved = (contract_no: string, status: string) =>
    ({ ...entry(contract_no, DAY), defendant: NAME, status, lawyer: null }) as RegisterEntry;
  const hints = (rows: BatchRow[], entries: RegisterEntry[] = []) =>
    sameDefendantHints(rows, defendantIndex(entries).unfinishedOf);

  it('登记表里有没完成的就提示，完成的不算；不拦保存', () => {
    const entries = [saved('AH9000008', 'not_started'), saved('AH9000009', 'generated')];
    const rows = rowsOf(A, B);
    const [a, b] = hints(rows, entries);
    expect(a).toContain('同一被告已有没完成的登记：AH9000008（没指派）。');
    expect(b).toBeNull();
    expect(issues(rows, entries)[0].blocked).toBe(false);
  });

  it('同一批里的几条互相提示，写明第几条；移除、改名后跟着变', () => {
    const rows = rowsOf(A, B, file(`AH9000003${NAME}诉讼审批表.pdf`));
    expect(hints(rows)).toEqual([
      expect.stringContaining('同一被告在这一批里还有第 3 条。'),
      null,
      expect.stringContaining('同一被告在这一批里还有第 1 条。'),
    ]);
    expect(hints(rows.slice(1))).toEqual([null, null]);
    const renamed = changeRow(rows, rows[1].key, { defendant: ` ${NAME} ` });
    expect(hints(renamed)[0]).toContain('还有第 2 条、第 3 条。');
  });

  it('两处都有时一起写；没填被告名称的不提示', () => {
    const rows = [...rowsOf(A, file(`AH9000003${NAME}诉讼审批表.pdf`))];
    const [first] = hints(rows, [saved('AH9000008', 'in_progress')]);
    expect(first).toContain('AH9000008（没指派）；在这一批里还有第 2 条。可能需要合并起诉');
    expect(hints(addBlank(addBlank([], DAY), DAY))).toEqual([null, null]);
  });
});
