// 联系人一栏：列表 ⇄ 一行文字；律师改过的文字写回起诉状用的列表（#276）。数据全部虚构
import { describe, expect, it } from 'vitest';
import { applyEditMap, buildEditedRows, LAWYER_EDIT_SRC, withValidations } from './build-review-fields';
import { contactsText, parseContacts } from './contacts';
import type { ExtractedFields } from './types';

const OCR = '《虚构审批表.pdf》第1页（OCR识别，请核实）';
const contact = (name: string | null, phone: string | null, src = OCR) => ({
  name: { value: name, src },
  phone: { value: phone, src },
});
const ZHANG = contact('张三', '13800000001');
const LI = contact('李四', '13800000002');

const pairs = (text: string) =>
  parseContacts(text, [], LAWYER_EDIT_SRC).map((c) => [c.name.value, c.phone.value]);

describe('联系人显示成一行文字', () => {
  it('多位用「；」隔开，缺的写「？」，整条为空的丢弃，没有时为 null', () => {
    expect(contactsText([ZHANG, contact('李四', null)])).toBe('张三（13800000001）；李四（？）');
    expect(contactsText([contact(null, null)])).toBeNull();
    expect(contactsText(undefined)).toBeNull();
  });
});

describe('律师改过的文字拆回姓名和电话', () => {
  it.each([
    ['张三（13800000001）', [['张三', '13800000001']]],
    ['张三(138 0000 0001)', [['张三', '138 0000 0001']]],
    ['张三 13800000001', [['张三', '13800000001']]],
    ['张三：0512-12345678', [['张三', '0512-12345678']]],
    ['13800000001', [['', '13800000001']]],
    ['张三', [['张三', '']]],
    ['张三（？）', [['张三', '']]],
    ['？（13800000001）', [['？', '13800000001']]],
    ['张三（13800000001）；李四 13800000002\n王五', [['张三', '13800000001'], ['李四', '13800000002'], ['王五', '']]],
  ])('%j', (text, expected) => {
    const blankToNull = expected.map((pair) => pair.map((v) => (v === '' || v === '？' ? null : v)));
    expect(pairs(text)).toEqual(blankToNull);
  });

  it('认不出的写法整段保留，不丢字', () => {
    for (const text of ['张三（项目经理）', '张三（13800000001），李四（13800000002）', '张三 0512-12345678转801']) {
      expect(pairs(text)).toEqual([[text, null]]);
    }
  });

  it('清空、只剩标点或问号的为空列表', () => {
    for (const text of ['', '  ', '；', '？（？）']) expect(pairs(text)).toEqual([]);
  });
});

describe('联系人写回（applyEditMap）', () => {
  const fields = { contacts: [ZHANG, LI] } as unknown as ExtractedFields;

  it('改过的那一位出处写律师修改；没改的保留原出处，起诉状仍标待核实', () => {
    const sent = applyEditMap(fields, { contacts: '张三（13900000009）；李四（13800000002）' });
    expect(sent.contacts).toEqual([contact('张三', '13900000009', LAWYER_EDIT_SRC), LI]);
    expect(fields.contacts).toEqual([ZHANG, LI]); // 原来的字段不变
  });

  it('没有改联系人时原样提交', () => {
    expect(applyEditMap(fields, {}).contacts).toEqual([ZHANG, LI]);
  });

  it('材料里没有联系人、律师补填：写进提交的字段，这一行不再显示缺失；清空的显示缺失', () => {
    const none = {} as unknown as ExtractedFields;
    expect(applyEditMap(none, { contacts: '王五 13800000003' }).contacts).toEqual([
      contact('王五', '13800000003', LAWYER_EDIT_SRC),
    ]);
    const status = (f: ExtractedFields, contacts: string) =>
      withValidations(buildEditedRows(f, [], { contacts }), f, []).find((r) => r.key === 'contacts')?.status;
    expect(status(none, '王五 13800000003')).toBe('normal');
    expect(status(fields, '')).toBe('missing');
  });
});
