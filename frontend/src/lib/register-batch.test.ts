// 批量登记的测试：按文件名列出、重复与上限、日期和指派、哪几条不能保存。名称、编号均为虚构
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';
import type { RegisterEntry } from './register';
import {
  addBlank,
  addFiles,
  assignChecked,
  BATCH_MAX,
  batchItems,
  changeDay,
  changeRow,
  dropStaleRepeats,
  rowIssues,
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
  ({ contract_no, received_on }) as RegisterEntry;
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
  it('登记过的写明收到日期，不计空格、大小写、全角半角；确认后可以保存', () => {
    const rows = rowsOf(A);
    // 同一天登记过两条，日期只写一次
    const entries = [entry('ａｈ 9000001', '2026-12-20'), entry('AH9000001', '2026-12-20')];
    expect(issues(rows, entries)[0]).toMatchObject({
      repeat: '已登记过（12月20日收到）',
      blocked: true,
    });
    const confirmed = changeRow(rows, rows[0].key, { repeated: true });
    expect(issues(confirmed, entries)[0].blocked).toBe(false);
    expect(batchItems(confirmed)[0].allow_duplicate).toBe(true);
  });

  it('同一批里只问后面的一条', () => {
    const [a, b] = rowsOf(A, B);
    const rows = changeRow([a, b], b.key, { contract_no: 'ah9000001' });
    expect(issues(rows).map((i) => i.repeat)).toEqual([null, '与第 1 条编号相同']);
  });

  it('确认后又换了编号，要重新确认；改别的不用', () => {
    const [a] = changeRow(rowsOf(A), 1, { repeated: true });
    expect(changeRow([a], a.key, { defendant: '虚构乙公司' })[0].repeated).toBe(true);
    expect(changeRow([a], a.key, { contract_no: 'AH9000009' })[0].repeated).toBe(false);
  });

  describe('编号不再重复，之前的确认不算数', () => {
    /** 几条编号相同，除第 1 条外都确认过「再次要求起诉」 */
    const confirmed = (count: number) =>
      rowsOf(...Array.from({ length: count }, (_, i) => file(A.name, i))).map((r, i) => ({
        ...r,
        repeated: i > 0,
      }));
    const repeated = (rows: BatchRow[], entries: RegisterEntry[] = []) =>
      dropStaleRepeats(rows, entries).map((r) => r.repeated);
    const registered = [entry('AH9000001', '2026-12-20')];

    it('移除前一条后清掉，别人抢先登记同一编号时要重新确认', () => {
      const rows = dropStaleRepeats(confirmed(2).slice(1), []);
      expect(rows[0].repeated).toBe(false);
      expect(batchItems(rows)[0].allow_duplicate).toBe(false);
      expect(issues(rows, registered)[0].blocked).toBe(true);
    });

    it.each(['AH9000009', ''])('前一条的编号改成「%s」后清掉', (contract_no) => {
      const rows = confirmed(2);
      expect(repeated(changeRow(rows, rows[0].key, { contract_no }))).toEqual([false, false]);
    });

    it('三条同编号，移除第 1 条：只清新的第 1 条', () => {
      expect(repeated(confirmed(3).slice(1))).toEqual([false, true]);
    });

    it('仍然重复的不清；与前一条相同变成已登记过，也不清', () => {
      expect(repeated(confirmed(2))).toEqual([false, true]);
      expect(repeated(confirmed(2).slice(1), registered)).toEqual([true]);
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
