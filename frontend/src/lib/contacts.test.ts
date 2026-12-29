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
    ['张三（(0512)12345678）', [['张三', '(0512)12345678']]],
    ['张三 (0512)12345678', [['张三', '(0512)12345678']]],
    ['张三（１３８００００００００１）', [['张三', '１３８００００００００１']]],
    ['张三（138\n0000 0001）', [['张三', '138\n0000 0001']]],
    ['张三（13800000001），李四（13800000002）', [['张三', '13800000001'], ['李四', '13800000002']]],
    ['张三（？），王五（13800000003）、赵六（）。', [['张三', ''], ['王五', '13800000003'], ['赵六', '']]],
    ['张三（13800000001）；李四 13800000002\n王五', [['张三', '13800000001'], ['李四', '13800000002'], ['王五', '']]],
  ])('%j', (text, expected) => {
    const blankToNull = expected.map((pair) => pair.map((v) => (v === '' || v === '？' ? null : v)));
    expect(pairs(text)).toEqual(blankToNull);
  });

  it('认不出的写法整段保留，不丢字', () => {
    for (const text of ['张三（项目经理）', '张三（项目经理），13800000001', '张三 0512-12345678转801']) {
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

  const TEXT = '《虚构审批表.docx》联系人栏';
  const WANG = contact('王五', '13800000003', LAWYER_EDIT_SRC);
  const NEW_LI = contact('李四', '13900000009', LAWYER_EDIT_SRC);
  const BOTH = '0512-12345678；13800000001';

  it.each<[string, ExtractedFields['contacts'], string, ExtractedFields['contacts']]>([
    ['用「，」加一位', [ZHANG], '张三（13800000001），王五（13800000003）', [ZHANG, WANG]],
    ['用「、」加一位', [ZHANG], '张三（13800000001）、王五（13800000003）', [ZHANG, WANG]],
    ['半角逗号加一位', [ZHANG], '张三（13800000001）, 王五(13800000003)', [ZHANG, WANG]],
    ['加在前面', [ZHANG], '王五（13800000003）、张三（13800000001）', [WANG, ZHANG]],
    ['没有电话的后面加一位', [contact('张三', null)], '张三（？），王五（13800000003）', [contact('张三', null), WANG]],
    ['调换顺序并改用「、」', [ZHANG, LI], '李四（13800000002）、张三（13800000001）', [LI, ZHANG]],
    ['改用「。」隔开', [ZHANG, LI], '张三（13800000001）。李四（13800000002）', [ZHANG, LI]],
    ['末尾加「。」', [ZHANG], '张三（13800000001）。', [ZHANG]],
    ['原电话含「；」', [contact('张三', BOTH), LI], `张三（${BOTH}）；李四（13900000009）`, [contact('张三', BOTH), NEW_LI]],
    ['原电话含「；」，改完又改回原文', [contact('张三', BOTH), LI], `张三（${BOTH}）；李四（13800000002）`, [contact('张三', BOTH), LI]],
    ['原电话含换行', [contact('张三', '0512-\n12345678'), LI], '张三（0512-\n12345678）；李四（13900000009）', [contact('张三', '0512-\n12345678'), NEW_LI]],
    ['原姓名含换行', [contact('张\n三', '13800000001'), LI], '张\n三（13800000001）；李四（13900000009）', [contact('张\n三', '13800000001'), NEW_LI]],
    ['原姓名前有空格', [contact(' 张三', '13800000001'), LI], ' 张三（13800000001）；李四（13900000009）', [contact(' 张三', '13800000001'), NEW_LI]],
    ['原姓名带正则符号', [contact('张三[a+', '13800000001'), LI], '张三[a+（13800000001）；李四（13900000009）', [contact('张三[a+', '13800000001'), NEW_LI]],
    ['显示文字相同的两条删掉一条，留要核实的（扫描的在前）', [ZHANG, contact('张三', '13800000001', TEXT)], '张三（13800000001）', [ZHANG]],
    ['显示文字相同的两条删掉一条，留要核实的（扫描的在后）', [contact('张三', '13800000001', TEXT), ZHANG], '张三（13800000001）', [ZHANG]],
    [
      '一位的显示文字是另一位的后半截',
      [contact('李四', '13800000002', TEXT), contact('张三、李四', '13800000002')],
      '张三、李四（13800000002）；王五（13800000003）',
      [contact('张三、李四', '13800000002'), WANG],
    ],
  ])('没改动的那位沿用原条目：%s', (_, contacts, text, expected) => {
    const original = { contacts } as unknown as ExtractedFields;
    expect(applyEditMap(original, { contacts: text }).contacts).toEqual(expected);
  });

  it.each<[string, string, [string | null, string][]]>([
    ['只改姓名', '张叁（13800000001）', [['张叁', LAWYER_EDIT_SRC], ['13800000001', OCR]]],
    ['姓名前加字，不当成没改动', '小张三（13800000001）', [['小张三', LAWYER_EDIT_SRC], ['13800000001', OCR]]],
    ['只改括号', '张三(13800000001)', [['张三', OCR], ['13800000001', OCR]]],
    ['号码改成全角、加空格', '张三 １３８ ００００ ０００１', [['张三', OCR], ['１３８ ００００ ０００１', OCR]]],
    ['后面加备注', '张三（13800000001）项目经理', [['张三（13800000001）项目经理', OCR], [null, LAWYER_EDIT_SRC]]],
    ['改了号码', '张三（13800000012）', [['张三', LAWYER_EDIT_SRC], ['13800000012', LAWYER_EDIT_SRC]]],
    ['号码后面多了几位', '张三（1380000000123）', [['张三', LAWYER_EDIT_SRC], ['1380000000123', LAWYER_EDIT_SRC]]],
  ])('改过的那位号码没动时，号码仍写原来的出处：%s', (_, text, [name, phone]) => {
    // 同一个号码在文字版材料里也有：取要核实的那处
    const original = { contacts: [contact('李四', '13800000001', TEXT), ZHANG] } as unknown as ExtractedFields;
    expect(applyEditMap(original, { contacts: text }).contacts).toEqual([
      { name: { value: name[0], src: name[1] }, phone: { value: phone[0], src: phone[1] } },
    ]);
  });

  it('只改姓名、原电话中间有换行或区号换了写法：号码仍写原来的出处', () => {
    const phoneOf = (phone: string, text: string) =>
      parseContacts(text, [contact('张三', phone)], LAWYER_EDIT_SRC).map((c) => c.phone);
    expect(phoneOf('0512-\n12345678', '张叁（0512-\n12345678）')).toEqual([{ value: '0512-\n12345678', src: OCR }]);
    expect(phoneOf('0512-12345678', '张三（(0512)12345678）')).toEqual([{ value: '(0512)12345678', src: OCR }]);
  });

  /** 只有一位、姓名和电话都是扫描识别的，律师改成 text 后，号码的出处；认不出写法的，号码在姓名里 */
  const phoneSrc = (phone: string, text: string) => {
    const [c] = parseContacts(text, [contact('张三', phone)], LAWYER_EDIT_SRC);
    return c.phone.value === null ? c.name.src : c.phone.src;
  };

  it.each([
    ['有遮挡', '138****0001', '张叁（138****0001）'],
    ['数字识别成了字母', '138OOOO0001', '张叁（138OOOO0001）'],
    ['用点隔开', '138.0000.0001', '张叁（138.0000.0001）'],
    ['用点隔开，改成连写', '138.0000.0001', '张叁（13800000001）'],
    ['空格后加第二个号码', '13800000001', '张三（13800000001 13900000009）'],
    ['空格隔开的两个号码删掉一个', '13800000001 13900000009', '张三（13800000001）'],
    ['空格隔开的两个号码只改一个', '13800000001 13900000009', '张三（13800000001 13700000007）'],
    ['加 +86', '13800000001', '张三（+86 13800000001）'],
    ['加 +86，中间没有空格', '13800000001', '张三（+8613800000001）'],
    ['去掉 0086', '0086 138 0000 0001', '张三（13800000001）'],
    ['短号', '8001', '张叁（8001）'],
    ['没有数字', '见附件', '张叁（见附件）'],
    ['备注以数字开头', '13800000001', '张叁 13800000001 2号楼'],
  ])('原号码还在，仍写原来的出处：%s', (_, phone, text) => {
    expect(phoneSrc(phone, text)).toBe(OCR);
  });

  it.each([
    ['漏识别的末位补上', '1380000000', '张三（13800000001）'],
    ['遮挡补全', '138****0001', '张三（13812340001）'],
    ['字母 O 改成数字', '138OOOO0001', '张三（13800000001）'],
    ['只改末组', '138 0000 0001', '张三（138 0000 0009）'],
    ['带 0086 的只改末组', '0086 138 0000 0001', '张三（0086 138 0000 0009）'],
    ['短号换成手机', '8001', '张三（13800018001）'],
  ])('号码改过，写律师修改：%s', (_, phone, text) => {
    expect(phoneSrc(phone, text)).toBe(LAWYER_EDIT_SRC);
  });

  it('号码在姓名一栏里的，同样按号码动没动定出处', () => {
    const nameOf = (text: string) =>
      parseContacts(text, [contact('张三 138.0000.0001', null)], LAWYER_EDIT_SRC)[0];
    expect(nameOf('张叁（13800000001）').phone.src).toBe(OCR);
    expect(nameOf('张三（13900000009）').phone.src).toBe(LAWYER_EDIT_SRC);
  });

  it.each<[string, ExtractedFields['contacts'][number], string]>([
    ['没有电话，删掉「（？）」', contact('张三', null), '张三'],
    ['删掉号码只留姓名', ZHANG, '张三'],
    ['电话是文字版材料的，只改括号', { ...ZHANG, phone: { value: '13800000001', src: TEXT } }, '张三(13800000001)'],
    ['原姓名前有空格', contact(' 张三', '13800000001'), '张三'],
  ])('没写新号码、姓名没动，姓名仍写原来的出处：%s', (_, original, text) => {
    expect(parseContacts(text, [original], LAWYER_EDIT_SRC)[0].name).toEqual({ value: '张三', src: OCR });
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
