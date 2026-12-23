// 附件文件名拆分的测试：拆得准的填，拿不准的留空，改贴后不留下前一个文件的内容。名称、编号均为虚构
import { describe, expect, it } from 'vitest';
import { fillFromAttachment, parseAttachmentName } from './attachment-name';

describe('附件文件名拆分', () => {
  it.each([
    ['AH9000001南京虚构置业有限公司诉讼审批表.pdf', 'AH9000001', '南京虚构置业有限公司'],
    ['AH9000001-南京虚构（集团）有限公司-诉讼审批表(1).pdf', 'AH9000001', '南京虚构（集团）有限公司'],
    ['南京虚构置业有限公司AH9000001诉讼审批表.PDF', 'AH9000001', '南京虚构置业有限公司'],
    ['ＡＨ９０００００１ 虚构市第一人民医院起诉审批表.pdf', 'AH9000001', '虚构市第一人民医院'],
    ['C:\\下载\\AH9000001虚构置业有限公司审批表.pdf', 'AH9000001', '虚构置业有限公司'],
    ['/Users/x/2026/AH9000001虚构置业有限公司审批表.pdf', 'AH9000001', '虚构置业有限公司'],
    ['\u202aAH9000001\u200b虚构置业有限公司上海分公司审批表.pdf', 'AH9000001', '虚构置业有限公司上海分公司'],
    ['AH9000001南京虚构置业有限公司诉讼审批表V20261223.pdf', 'AH9000001', '南京虚构置业有限公司'],
    // 字母加 8 位数也可能就是编号，只排除认得的几种前缀
    ['AH20250101 南京虚构置业有限公司 诉讼审批表.pdf', 'AH20250101', '南京虚构置业有限公司'],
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
    ['scan20261223南京虚构置业有限公司诉讼审批表.pdf', '', ''],
    ['IMG20261223.pdf', '', ''],
    ['南京虚构置业有限公司诉讼审批表V20261223.pdf', '', '南京虚构置业有限公司'],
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
    'AH9000001 张三 南京虚构置业有限公司诉讼审批表.pdf',
    'AH9000001质保金南京虚构置业有限公司诉讼审批表.pdf',
    'AH9000001到期款南京虚构置业有限公司诉讼审批表.pdf',
    'AH9000001进度款南京虚构置业有限公司诉讼审批表.pdf',
    'AH9000001尾款南京虚构置业有限公司诉讼审批表.pdf',
    'AH9000001紧急南京虚构置业有限公司诉讼审批表.pdf',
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
