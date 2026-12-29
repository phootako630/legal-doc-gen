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
  const edited = (name: string, phone: string | null) => contact(name, phone, LAWYER_EDIT_SRC);
  const WANG = edited('王五', '13800000003');
  const NEW_LI = edited('李四', '13900000009');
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

  it.each([' ', '', '/', ' / ', '和', ' 和 ', '以及', '及', '与'])('没改动的那位旁边加一位，中间写的是 %j', (gap) => {
    const added = (contacts: ExtractedFields['contacts'], text: string) =>
      applyEditMap({ contacts } as unknown as ExtractedFields, { contacts: text }).contacts;
    const [zhang, wang] = ['张三（13800000001）', '王五（13800000003）'];
    expect(added([ZHANG], zhang + gap + wang)).toEqual([ZHANG, WANG]);
    expect(added([ZHANG], wang + gap + zhang)).toEqual([WANG, ZHANG]);
    expect(added([ZHANG], `${zhang}${gap}${wang}${gap}李四（13900000009）`)).toEqual([ZHANG, WANG, NEW_LI]);
    expect(added([ZHANG], `${wang}${gap}${zhang}${gap}李四（13900000009）`)).toEqual([WANG, ZHANG, NEW_LI]);
    expect(added([ZHANG, LI], `${zhang}${gap}李四（13800000002）`)).toEqual([ZHANG, LI]);
  });

  it.each<[string, ExtractedFields['contacts'], string, ExtractedFields['contacts']]>([
    ['「和」前面有空格、后面没有，是姓', [ZHANG], '张三（13800000001） 和小明（13800000003）', [ZHANG, edited('和小明', '13800000003')]],
    ['原来就姓「和」的没改动，不当成连接词', [ZHANG, contact('和小明', '13800000003')], '张三（13800000001）和小明（13800000003）', [ZHANG, contact('和小明', '13800000003')]],
    ['原姓名前加了「和」是改过的', [contact('小明', '13800000003'), ZHANG], '张三（13800000001） 和小明（13800000003）', [ZHANG, edited('和小明', '13800000003')]],
    ['加字的那位跟在别人后面，仍是改过的', [ZHANG], '王五（13800000003） 小张三（13800000001）', [WANG, edited('小张三', '13800000001')]],
    ['新加的那位没有电话', [ZHANG], '张三（13800000001） 王五（？）', [ZHANG, edited('王五', null)]],
    ['新加的那位后面有备注', [ZHANG], '张三（13800000001） 王五（13800000003）项目经理', [ZHANG, edited('王五（13800000003）项目经理', null)]],
    ['只写姓名的加在前面', [ZHANG], '王五、张三（13800000001）', [edited('王五', null), ZHANG]],
    [
      '没改动的几位号码有遮挡',
      [contact('张三', '138****0001'), contact('李四', '139****0002')],
      '张三（138****0001） 李四（139****0002）王五（13800000003）',
      [contact('张三', '138****0001'), contact('李四', '139****0002'), WANG],
    ],
    [
      '原姓名里就有几位的姓名和电话，整条没改动',
      [contact('张三（13800000001） 李四（13800000002）', null)],
      '张三（13800000001） 李四（13800000002）（？） 王五（13800000003）',
      [contact('张三（13800000001） 李四（13800000002）', null), WANG],
    ],
  ])('没用标点隔开的几位：%s', (_, contacts, text, expected) => {
    const original = { contacts } as unknown as ExtractedFields;
    expect(applyEditMap(original, { contacts: text }).contacts).toEqual(expected);
  });

  it.each([
    '张三（13800000001） 项目经理',
    '张三（13800000001）/项目经理',
    '张三（13800000001）（项目经理）',
    '张三（13800000001） 项目经理，王五（13800000003）',
    '张三（13800000001）（13900000009）',
    '张三（13800000001）/（13900000009）',
    '张三（13800000001）和（13900000009）',
    '张三（13800000001） 和 （13900000009）',
    '张三（13800000001）&（13900000009）',
    '张三（13800000001）（2）号楼',
  ])('后面不是另一位的「姓名（电话）」，不拆，仍是改过的一位：%s', (text) => {
    expect(applyEditMap(fields, { contacts: text }).contacts).toEqual([edited(text, null)]);
  });

  it.each([
    '0512-12345678转801',
    '手机：13900000009',
    '139****0009',
    '13900000009，13700000007',
    '项目经理，13900000009',
    '13900000009 微信同号',
    '项目经理）（13900000009',
  ])('新加的那位括号里不是纯号码，没改动的那位仍沿用原条目：王五（%s）', (inner) => {
    const [zhang, wang] = ['张三（13800000001）', `王五（${inner}）`];
    const li = '李四（13800000002）';
    const after = (text: string) => applyEditMap(fields, { contacts: text }).contacts;
    for (const gap of ['', ' ', '和', '，']) {
      expect(after(zhang + gap + wang)).toEqual([ZHANG, edited(wang, null)]);
      expect(after(wang + gap + zhang)).toEqual([edited(wang, null), ZHANG]);
      expect(after(zhang + gap + wang + gap + li)).toEqual([ZHANG, edited(wang, null), LI]);
    }
  });

  it('改过的那位换成分机号，空格后面没改动的那位仍沿用原条目', () => {
    const text = '张三（0512-12345678转801） 李四（13800000002）';
    expect(applyEditMap(fields, { contacts: text }).contacts).toEqual([
      edited('张三（0512-12345678转801）', null),
      LI,
    ]);
  });

  it.each(['，以及', '；以及', ' 以及', '、及', '，与', '或', '，或', ' & ', ' | ', '！', '，/'])(
    '两位之间写的是 %j，没改动的仍沿用原条目',
    (gap) => {
      const after = (text: string) => applyEditMap(fields, { contacts: text }).contacts;
      expect(after(`张三（13800000001）${gap}李四（13800000002）`)).toEqual([ZHANG, LI]);
      expect(after(`张三（13900000009）${gap}李四（13800000002）`)).toEqual([edited('张三', '13900000009'), LI]);
    },
  );

  it.each<[string, string, ExtractedFields['contacts']]>([
    ['整段加引号', '“张三（13800000001）；李四（13800000002）”', [ZHANG, LI]],
    ['每位各加引号', '“张三（13800000001）”“李四（13800000002）”', [ZHANG, LI]],
    ['新加的那位前面是「，以及」', '张三（13800000001），以及王五（13800000003）', [ZHANG, WANG]],
    ['新加的那位在前面、没写电话', '王五，以及张三（13800000001）', [edited('王五', null), ZHANG]],
    ['「和」是姓，前面加了算改过', '张三（13800000001）；和李四（13800000002）', [ZHANG, edited('和李四', '13800000002')]],
    ['新加的那位姓名加了括号', '张三（13800000001） 【王五】（13800000003）', [ZHANG, edited('【王五】', '13800000003')]],
  ])('旁边的标点、符号、连接词：%s', (_, text, expected) => {
    expect(applyEditMap(fields, { contacts: text }).contacts).toEqual(expected);
  });

  it.each<[string, string, string]>([
    ['1、', '；', '2、'],
    ['1. ', '\n', '2. '],
    ['1. ', ' ', '2. '],
    ['１．', '；', '２．'],
    ['（1）', '；', '（2）'],
    ['1）', '；', '2）'],
    ['①', '', '②'],
    ['一、', '；', '二、'],
    ['1、', '，', '2、'],
  ])('段首的序号去掉：%j', (first, gap, second) => {
    const after = (zhang: string, li: string) =>
      applyEditMap(fields, { contacts: first + zhang + gap + second + li }).contacts;
    expect(after('张三（13800000001）', '李四（13800000002）')).toEqual([ZHANG, LI]);
    expect(after('张三（13900000009）', '李四（13800000002）')).toEqual([edited('张三', '13900000009'), LI]);
    expect(after('张三（13800000001）', '王五（13800000003）')).toEqual([ZHANG, WANG]);
  });

  it('像序号的号码不误删', () => {
    expect(pairs('12.34567890')).toEqual([['12.34567890', null]]);
    expect(pairs('王五（0512-12345678、79）；赵六（0512-12345678；79）')).toEqual([
      ['王五', '0512-12345678、79'],
      ['赵六（0512-12345678；79）', null],
    ]);
  });

  it.each<[string, string, string, string | null]>([
    ['只改姓名', '张叁（13800000001）', '张叁', '13800000001'],
    ['姓名前加字，不当成没改动', '小张三（13800000001）', '小张三', '13800000001'],
    ['只加备注', '张三（13800000001）项目经理', '张三（13800000001）项目经理', null],
    ['只改号码写法', '张三（１３８ ００００ ０００１）', '张三', '１３８ ００００ ０００１'],
  ])('改过的那位整位算核对过，没动的另一位仍是原出处：%s', (_, text, name, phone) => {
    expect(applyEditMap(fields, { contacts: `${text}；李四（13800000002）` }).contacts).toEqual([
      contact(name, phone, LAWYER_EDIT_SRC),
      LI,
    ]);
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
