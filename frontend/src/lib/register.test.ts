// 起诉登记表的前端口径测试：附件文件名拆分、筛选条件、以前月份没完成的、导入时的选择。名称、编号均为虚构
import { describe, expect, it } from 'vitest';
import {
  beforeThisMonth,
  defaultChoice,
  earlierUnfinished,
  formatDateTime,
  importItems,
  inRange,
  monthOf,
  monthRange,
  parseAttachmentName,
  textMatches,
  type ImportRow,
  type RegisterEntry,
} from './register';

describe('附件文件名拆分', () => {
  it.each([
    ['AH9000001南京虚构置业有限公司诉讼审批表.pdf', 'AH9000001', '南京虚构置业有限公司'],
    ['AH9000001-南京虚构（集团）有限公司-诉讼审批表(1).pdf', 'AH9000001', '南京虚构（集团）有限公司'],
    ['南京虚构置业有限公司AH9000001诉讼审批表.PDF', 'AH9000001', '南京虚构置业有限公司'],
    ['ＡＨ９０００００１ 虚构市第一人民医院起诉审批表.pdf', 'AH9000001', '虚构市第一人民医院'],
    ['C:\\下载\\AH9000001虚构置业有限公司审批表.pdf', 'AH9000001', '虚构置业有限公司'],
  ])('%s', (name, contract_no, defendant) => {
    expect(parseAttachmentName(name)).toEqual({ contract_no, defendant });
  });

  it.each([
    ['审批表.pdf', '', ''],
    ['扫描件20261223.pdf', '', ''],
    ['南京虚构置业有限公司诉讼审批表.pdf', '', '南京虚构置业有限公司'],
    ['AH9000001诉讼审批表.pdf', 'AH9000001', ''],
    ['AH9000001张某诉讼审批表.pdf', 'AH9000001', ''],
    ['AH9000001、AH9000002南京虚构置业有限公司诉讼审批表.pdf', '', ''],
    ['AH9000001南京虚构置业有限公司.pdf', 'AH9000001', ''],
  ])('拆不出的留空，不猜：%s', (name, contract_no, defendant) => {
    expect(parseAttachmentName(name)).toEqual({ contract_no, defendant });
  });
});

describe('筛选', () => {
  it('文字不计空格、大小写、全角半角', () => {
    expect(textMatches('ＡＨ 9000001', 'ah9000')).toBe(true);
    expect(textMatches('虚构（集团）', '虚构(集')).toBe(true);
    expect(textMatches('虚构甲', '乙')).toBe(false);
  });

  it('日期两头都算，空日期不落在任何范围里', () => {
    const range = { from: '2026-12-01', to: '2026-12-31' };
    expect(['2026-11-30', '2026-12-01', '2026-12-31', '2027-01-01'].map((d) => inRange(d, range))).toEqual(
      [false, true, true, false],
    );
    expect(inRange(null, range)).toBe(false);
    expect(inRange(null, {})).toBe(true);
  });

  it('月份与日期范围互换', () => {
    expect(monthRange('2028-02')).toEqual({ from: '2028-02-01', to: '2028-02-29' });
    expect(monthOf(monthRange('2026-12'))).toBe('2026-12');
    expect(monthOf({ from: '2026-12-01', to: '2026-12-30' })).toBe('');
    expect(monthOf(undefined)).toBe('');
    expect(beforeThisMonth('2026-01-15')).toEqual({ to: '2025-12-31' });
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

  it('时间按北京时间', () => {
    expect(formatDateTime(Date.UTC(2026, 11, 22, 16, 5) / 1000)).toBe('2026-12-23 00:05');
  });
});

describe('导入时的选择', () => {
  const values = { defendant: '虚构甲', contract_no: 'AH1', received_on: '2026-12-01', note: '' };
  const target = { entry_id: 'e1', version: 3, received_on: '2026-11-01', values, changes: [] };
  const row = (n: number, kind: ImportRow['kind']): ImportRow => ({
    row: n,
    kind,
    values: kind === 'error' ? null : values,
    targets: kind === 'update' || kind === 'choose' ? [target] : [],
    message: '',
  });
  const rows = [row(2, 'add'), row(3, 'update'), row(4, 'choose'), row(5, 'same'), row(6, 'error')];

  it('日期不同的不替管理员选，其余按默认处理', () => {
    const choices = new Map(rows.map((r) => [r.row, defaultChoice(r)]));
    expect(choices.get(4)).toBeNull();
    expect(importItems(rows, choices)).toEqual([{ values }, { values, entry_id: 'e1', version: 3 }]);
  });

  it('按管理员改过的选择提交', () => {
    const choices = new Map([[2, 'skip'], [3, 'skip'], [4, 'add']]);
    expect(importItems(rows, choices)).toEqual([{ values }]);
  });
});
