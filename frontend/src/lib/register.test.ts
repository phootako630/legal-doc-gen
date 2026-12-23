// 起诉登记表的前端口径测试：附件文件名拆分、筛选条件、以前月份没完成的、导入时的选择。名称、编号均为虚构
import { describe, expect, it } from 'vitest';
import {
  beforeThisMonth,
  defaultChoice,
  earlierUnfinished,
  fillFromAttachment,
  formatDateTime,
  importItems,
  inRange,
  monthOf,
  monthRange,
  parseAttachmentName,
  textMatches,
  type ImportChoice,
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
    ['/Users/x/2026/AH9000001虚构置业有限公司审批表.pdf', 'AH9000001', '虚构置业有限公司'],
    ['\u202aAH9000001\u200b虚构置业有限公司上海分公司审批表.pdf', 'AH9000001', '虚构置业有限公司上海分公司'],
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
    ['AH9000001.pdf', 'AH9000001', ''],
    ['AH9000001.docx.pdf', 'AH9000001', ''],
  ])('拆不出的留空，不猜：%s', (name, contract_no, defendant) => {
    expect(parseAttachmentName(name)).toEqual({ contract_no, defendant });
  });

  it.each([
    'AH9000001-02南京虚构置业有限公司诉讼审批表.pdf',
    'AH9000001－02南京虚构置业有限公司诉讼审批表.pdf',
    'AH9000001_2南京虚构置业有限公司诉讼审批表.pdf',
    'AH9000001/2南京虚构置业有限公司诉讼审批表.pdf',
    'AH9000001.2南京虚构置业有限公司诉讼审批表.pdf',
    'AH9000001 - 2南京虚构置业有限公司诉讼审批表.pdf',
    'AH9000001（1）南京虚构置业有限公司诉讼审批表.pdf',
    'AH9000001A南京虚构置业有限公司诉讼审批表.pdf',
    'AH9000001A公司与B公司诉讼审批表.pdf',
    'AH9000001补1南京虚构置业有限公司诉讼审批表.pdf',
    'AH9000001等三份合同南京虚构置业有限公司诉讼审批表.pdf',
    'AH9000001和02南京虚构置业有限公司诉讼审批表.pdf',
    '2025AZ0012南京虚构置业有限公司诉讼审批表.pdf',
    '2025-AZ0012南京虚构置业有限公司诉讼审批表.pdf',
    '2025/AZ0012南京虚构置业有限公司诉讼审批表.pdf',
    'AH 9000001南京虚构置业有限公司诉讼审批表.pdf',
    '合同AH 9000001南京虚构置业有限公司诉讼审批表.pdf',
    'AH9000001-02.pdf',
  ])('编号可能只认出一截的，编号和名称都留空：%s', (name) => {
    expect(parseAttachmentName(name)).toEqual({ contract_no: '', defendant: '' });
  });

  it.each([
    '张三AH9000001南京虚构置业有限公司诉讼审批表.pdf',
    '转发AH9000001南京虚构置业有限公司诉讼审批表.pdf',
    '转发南京虚构置业有限公司AH9000001诉讼审批表.pdf',
    'AH9000001起诉南京虚构置业有限公司审批表.pdf',
    'AH9000001关于南京虚构置业有限公司诉讼审批表.pdf',
    'AH9000001（南京虚构置业有限公司）诉讼审批表.pdf',
    'AH9000001虚构甲公司与虚构乙公司诉讼审批表.pdf',
    'AH9000001虚构甲公司诉虚构乙公司审批表.pdf',
    'AH9000001张三诉虚构乙公司审批表.pdf',
    'AH9000001江苏分公司南京虚构置业有限公司诉讼审批表.pdf',
  ])('名称拿不准的只填编号：%s', (name) => {
    expect(parseAttachmentName(name)).toEqual({ contract_no: 'AH9000001', defendant: '' });
  });
});

describe('粘贴附件文件名后填入', () => {
  const NOTHING = { contract_no: '', defendant: '' };
  const FIRST = 'AH9000001南京虚构置业有限公司诉讼审批表.pdf';

  it('改贴另一个拆不出的，清掉上一个文件填进去的', () => {
    const first = fillFromAttachment(NOTHING, NOTHING, FIRST);
    expect(first.values).toEqual({ contract_no: 'AH9000001', defendant: '南京虚构置业有限公司' });
    expect(fillFromAttachment(first.values, first.filled, '审批表.pdf')).toEqual({
      values: NOTHING,
      filled: NOTHING,
    });
  });

  it('管理员手改过的保留，没改过的照常换', () => {
    const first = fillFromAttachment(NOTHING, NOTHING, FIRST);
    const edited = { ...first.values, defendant: '南京虚构改名有限公司' };
    const second = fillFromAttachment(edited, first.filled, 'AH9000002虚构乙有限公司审批表.pdf');
    expect(second.values).toEqual({ contract_no: 'AH9000002', defendant: '南京虚构改名有限公司' });
    // 再改贴一次，手改过的仍然不算自动填入的
    const third = fillFromAttachment(second.values, second.filled, '审批表.pdf');
    expect(third.values).toEqual({ contract_no: '', defendant: '南京虚构改名有限公司' });
  });

  it('逐字输入与一次粘贴结果相同', () => {
    for (const name of [FIRST, 'AH9000001-02南京虚构置业有限公司诉讼审批表.pdf', 'AH9000001.pdf']) {
      let state = { values: NOTHING, filled: NOTHING };
      for (let n = 1; n <= name.length; n++)
        state = fillFromAttachment(state.values, state.filled, name.slice(0, n));
      expect(state.values).toEqual(parseAttachmentName(name));
    }
  });
});

describe('筛选', () => {
  it('文字不计空格、大小写、全角半角', () => {
    expect(textMatches('ＡＨ 9000001', 'ah9000')).toBe(true);
    expect(textMatches('虚构（集团）', '虚构(集')).toBe(true);
    expect(textMatches('AH90\u200b00001', 'AH9000001')).toBe(true);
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
    can_add: kind === 'add' || kind === 'choose',
  });
  const rows = [row(2, 'add'), row(3, 'update'), row(4, 'choose'), row(5, 'same'), row(6, 'error')];

  it('日期不同的不替管理员选，其余按默认处理', () => {
    const choices = new Map(rows.map((r) => [r.row, defaultChoice(r)]));
    expect(choices.get(4)).toBeNull();
    expect(importItems(rows, choices)).toEqual([{ values }, { values, entry_id: 'e1', version: 3 }]);
  });

  it('按管理员改过的选择提交', () => {
    const choices = new Map<number, ImportChoice>([
      [2, { kind: 'skip' }],
      [3, { kind: 'skip' }],
      [4, { kind: 'add' }],
    ]);
    expect(importItems(rows, choices)).toEqual([{ values }]);
    choices.set(4, { kind: 'update', entryId: 'e1' });
    expect(importItems(rows, choices)).toEqual([{ values, entry_id: 'e1', version: 3 }]);
  });
});
