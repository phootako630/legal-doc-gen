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
  it('改统一的日期，单独改过的不跟着变', () => {
    const [a, b] = rowsOf(A, B);
    const rows = changeRow([a, b], b.key, { received_on: '2026-12-20' });
    expect(changeDay(rows, DAY, '2026-12-28').map((r) => r.received_on)).toEqual([
      '2026-12-28',
      '2026-12-20',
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
