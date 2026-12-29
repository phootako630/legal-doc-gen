// 审核页「需处理」清单（#586）：分不清本案合同的合成一件事、其余按原因合并、律师改好一项少一项、
// 重算后按新的受影响字段归组、旧后端没有标记也能显示；断点页只有核对结果。数据全部虚构
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { AttentionPanel } from '@/components/review/AttentionPanel';
import { ReviewStep } from '@/components/review/ReviewStep';
import { attentionList, CLEARED_REASON, SCANNED_REASON, type AttentionItem } from './attention-list';
import { liveValidationsView, nextOutcome, RECHECK_FAILED_NOTE } from './live-validations';
import { refreshedCase } from './review-workspace';
import type { CaseState, ValidateResponse, ValidationCheck } from './types';

const UNCLEAR = '材料里有多份合同，分不清哪一份是本案合同';
const check = (key: string, over: Partial<ValidationCheck>): ValidationCheck => ({
  key,
  passed: true,
  applicable: true,
  is_conflict: false,
  needs_review: false,
  message: key,
  related_fields: [],
  ...over,
});
const AMOUNT = check('amount_reconcile', {
  passed: false,
  is_conflict: true,
  message: '金额对不上',
  related_fields: ['total_amount', 'paid_amount'],
});
const CHECKS = [
  AMOUNT,
  check('materials', { needs_review: true, message: '未上传验收报告' }),
  check('date_valid', { message: '日期格式正确' }),
  check('credit_code', { applicable: false, passed: false, message: '没有信用代码，未核对' }),
  check('strategic', { applicable: false, message: '本案没有战略合同' }),
];
const CASE = {
  run_id: 'a'.repeat(32),
  validations: CHECKS,
  pending: null,
  contract_unclear: {
    contracts: ['虚构买卖合同.pdf', '虚构安装合同.pdf'],
    reason: '没有一份的合同编号与审批表对得上',
    fields: ['payment_clause_text', 'court_district', 'contract_title'],
  },
  extracted_fields: {
    contacts: [{ name: { value: '虚构联系人' }, phone: { value: '000' } }],
    defendant_legal_rep: { value: null, src: '没有企业信用信息' },
    defendant_address: { value: null, src: '按律师规则：没有企业信用信息' },
    contract_no: { value: 'XX-虚构-001', src: '《虚构审批表.pdf》' },
    contract_title: { value: '虚构安装合同', src: `${UNCLEAR}，待核实` },
    total_amount: { value: 100, src: '《虚构审批表.pdf》' },
    amount_currency: { value: '美元', src: '原文未找到，待核实' },
    paid_amount: { value: 1, src: '《虚构审批表.pdf》' },
    payment_clause_text: { value: null, src: UNCLEAR },
    court_district: { value: null, src: UNCLEAR },
  },
} as unknown as CaseState;

const keys = (items: AttentionItem[]) => items.map((i) => i.rows.map((r) => r.key));

function listOf(edits: Record<string, string> = {}, fresh?: ValidateResponse, current = CASE) {
  const outcome = fresh ? nextOutcome(null, current.validations, fresh) : null;
  const live = liveValidationsView(current.validations, edits, outcome);
  return attentionList(current, refreshedCase(current, live.refreshed).extracted_fields, edits, live);
}

describe('需处理清单', () => {
  it('分不清本案合同的合成一件事，其余按状态分开、原因相同的合成一条', () => {
    const list = listOf();
    expect(list.total).toBe(8);
    expect(list.unclear?.contracts).toEqual(['虚构买卖合同.pdf', '虚构安装合同.pdf']);
    expect(list.unclear?.rows.map((r) => r.key).sort()).toEqual(
      ['contract_title', 'court_district', 'payment_clause_text'],
    );
    expect(list.conflicts.map((i) => i.reason)).toEqual(['金额对不上']);
    expect(keys(list.conflicts)).toEqual([['total_amount', 'paid_amount']]);
    expect(keys(list.missing)).toEqual([['defendant_legal_rep', 'defendant_address']]);
    expect(keys(list.verify)).toEqual([['amount_currency']]); // 币种的提醒不丢
    expect(list.reminders).toEqual(['未上传验收报告']);
    expect(list.passed).toEqual(['日期格式正确']);
    expect(list.skipped).toEqual(['没有信用代码，未核对']); // 本案没有的情况不列
  });

  it('律师改好一项少一项；重算后仍受影响的字段按后端新给的算', () => {
    expect(listOf({ defendant_address: '虚构路9号' }).total).toBe(7);
    const court = { value: '虚构区', src: '争议条款约定' };
    const list = listOf(
      { payment_clause_text: '验收后付清' },
      {
        validations: [check('amount_reconcile', { message: '金额对得上' })],
        refreshed_fields: { court_district: court },
        contract_unclear_fields: ['contract_title', 'payment_clause_text'],
      },
    );
    expect(list.unclear?.rows.map((r) => r.key)).toEqual(['contract_title']);
    expect(list.conflicts).toEqual([]);
    expect(list.total).toBe(4);
  });

  it('只因扫描识别要核对的合成一条放最后；推出来的、另有疑问的仍单独列', () => {
    const tag = '（OCR识别，请核实）';
    const list = listOf({}, undefined, {
      ...CASE,
      contract_unclear: null,
      extracted_fields: {
        contacts: CASE.extracted_fields.contacts,
        contract_title: { value: '虚构安装合同', src: `《虚构待核实合同.pdf》第1页封面${tag}` },
        payment_clause_text: { value: '验收后付清', src: `第5页第4.2条${tag}（原文未找到，待核实）` },
        project_site: { value: '虚构路9号', src: `第2页第1.2条${tag}` },
        defendant_name: { value: '虚构公司', src: '按律师规则：以合同盖章页为准（合同为扫描件，OCR识别，请核实）' },
      },
    } as unknown as CaseState);
    expect(list.verify.at(-1)?.reason).toBe(SCANNED_REASON);
    expect(keys(list.verify).at(-1)?.sort()).toEqual(['contract_title', 'project_site']);
    expect(keys(list.verify)).toHaveLength(3);
  });

  it('律师清空了系统取到的值：写请填写，不写原来那个值的来源；原本就没有的保留原因', () => {
    const list = listOf({ contract_no: ' ', defendant_legal_rep: '' });
    expect(list.missing.map((i) => [i.rows.map((r) => r.key), i.reason])).toEqual([
      [['defendant_legal_rep', 'defendant_address'], '没有企业信用信息'],
      [['contract_no'], CLEARED_REASON],
    ]);
  });

  it('只因另有类型不明的材料要核对的合成一条，写明是哪份材料；另有疑问的仍单独列', () => {
    const tag = '（OCR识别，请核实）';
    // 与后端 clause_source.mark_unknown_materials 写的一致
    const note =
      '（另有类型不明的材料《虚构移交单（二）.pdf》、《虚构函件.pdf》，请核对这一项出自的是不是本案合同，待核实）';
    const verifyOf = (fields: Record<string, { value: string; src: string }>) =>
      listOf({}, undefined, {
        ...CASE,
        contract_unclear: null,
        extracted_fields: { contacts: CASE.extracted_fields.contacts, ...fields },
      } as unknown as CaseState).verify;
    const merged = {
      contract_title: { value: '虚构安装合同', src: `《虚构待核实合同.pdf》第1页封面${tag}${note}` },
      contract_party_b: { value: '虚构公司', src: `《虚构待核实合同.pdf》第3页盖章页${tag}${note}` },
      elevator_qty_contract: { value: '6', src: `合同约定台数（《虚构合同.pdf》第1.2条${tag}${note}）` },
    };
    const items = verifyOf({
      ...merged,
      payment_clause_text: { value: '验收后付清', src: `《虚构合同.pdf》第5页${tag}（原文未找到，待核实）${note}` },
      payment_clause_summary: { value: '验收后付清', src: `《虚构合同.pdf》第5页${tag}（AI 归纳，待核实）${note}` },
      payment_clause_location: { value: '第5条', src: `《虚构合同.pdf》${tag}${note}（原写作「第五条」，按代码核对改写）` },
    });
    expect(keys(items).at(-1)?.sort()).toEqual(Object.keys(merged).sort());
    expect(items.at(-1)?.reason).toBe(
      '另有类型不明的材料《虚构移交单（二）.pdf》、《虚构函件.pdf》，请核对这几项出自的是不是本案合同；从扫描件识别的，也请对照上传材料核对',
    );
    expect(keys(items).slice(0, -1).every((k) => k.length === 1)).toBe(true);
    expect(items).toHaveLength(4);
    // 只有一项时照原样列出
    expect(verifyOf({ contract_title: merged.contract_title })[0].reason).toContain('第1页封面');
  });

  describe('从扫描件识别的合成一条时', () => {
    const tag = '（OCR识别，请核实）';
    const note = '（另有类型不明的材料《虚构移交单.pdf》，请核对这一项出自的是不是本案合同，待核实）';
    /** 几项只因扫描识别的：标题、日期（附注与说明写在一个括号里）、台数（附注嵌套两层） */
    const scanned = {
      contract_title: `《虚构合同.pdf》第1页封面${tag}`,
      acceptance_latest_date: '《虚构验收报告.pdf》第2页批准日期（多份取最晚；OCR识别，请核实）',
      elevator_qty: `按验收报告台数（《虚构验收报告.pdf》 6 台，共 6 台${tag}；OCR识别，请核实）`,
    };
    const verifyOf = (srcs: Record<string, string>) => {
      const fields = Object.fromEntries(Object.entries(srcs).map(([k, src]) => [k, { value: '虚构内容', src }]));
      return listOf({}, undefined, {
        ...CASE,
        contract_unclear: null,
        extracted_fields: { contacts: CASE.extracted_fields.contacts, ...fields },
      } as unknown as CaseState).verify;
    };

    it('附注写在别的括号里、嵌套两层的也并进来', () => {
      const items = verifyOf(scanned);
      expect(items.map((i) => i.reason)).toEqual([SCANNED_REASON]);
      expect(keys(items)[0].sort()).toEqual(Object.keys(scanned).sort());
    });

    it('出处另有提醒的各自单列，原因写全', () => {
      const doubts = {
        // 分别与后端 nodes.py、clause_location.py、extraction.py 写的一致
        breach_interest_rate_text: `《虚构合同.pdf》第4页${tag}（抽到的条款只写了乙方的违约责任，费率没写明是甲方逾期付款的，没有采用；扫描识别页数已达上限，合同可能未读完，请查看合同材料）`,
        dispute_clause_location: `《虚构合同.pdf》第5页${tag}（主合同不止一份写有「争议按战略合同执行」，条款号写法未改，请律师核对）`,
        payment_clause_location: `《虚构合同.pdf》第3页${tag}（原写作「第三条」，合同用阿拉伯数字编条款，按代码核对改写）`,
        contract_no: `《虚构合同.pdf》第1页${tag}（原抽取「XX9000001虚构项目」，已去掉编号后的项目名）`,
        breach_clause_text: `《虚构合同.pdf》第4页${tag}（原条款另含乙方延迟交货等其他违约约定，只取甲方逾期付款部分）`,
      };
      const items = verifyOf({ ...scanned, ...doubts });
      expect(Object.fromEntries(items.slice(0, -1).map((i) => [i.rows.map((r) => r.key).join(), i.reason]))).toEqual(doubts);
      expect(items.at(-1)?.reason).toBe(SCANNED_REASON);
      expect(items.at(-1)?.rows).toHaveLength(3);
    });

    it.each([
      // 分别与后端 extraction.py、nodes.py、derived_fields.py 写的一致
      ['unpaid_amount', `《虚构审批表.pdf》安装合同栏（审批表同时列买卖、安装两份合同，按本案安装合同取）${tag}`],
      [
        'elevator_qty',
        `按验收报告台数（《虚构验收报告二.pdf》按报告首页计数 6 份（另有 2 页与已计数的报告设备代码 / 报告编号相同，不重复计数），共 6 台${tag}；OCR识别，请核实）`,
      ],
      [
        'payment_clause_location',
        `《虚构合同.pdf》第4条${tag}（付款条款原文出自第4.2条，比抽取的位置「第4条」更具体）（合同为扫描件，OCR识别，请核实）`,
      ],
      // 起算点由模型注明（prompts/prompt-a-clauses.md 的 warranty_period），写法不固定
      ['warranty_period', `《虚构合同.pdf》第8条（自移交之日起算）${tag}`],
      ['warranty_period', `《虚构合同.pdf》第8条（起算点为交付使用之日）${tag}`],
      ['warranty_period', `《虚构合同.pdf》第8条（自电梯验收合格并移交之日起算）${tag}`],
      ['warranty_period', `《虚构合同.pdf》第8条：质保期自移交之日起24个月${tag}`],
    ])('系统怎么取的、起算点另有约定，也单列写全：%s %s', (key, src) => {
      const others = Object.fromEntries(Object.entries(scanned).filter(([k]) => k !== key));
      const items = verifyOf({ ...others, [key]: src });
      expect(items.map((i) => i.reason)).toEqual([src, SCANNED_REASON]);
      expect(keys(items)[0]).toEqual([key]);
    });

    it.each(['自电梯验收合格之日起算', '自验收合格起算', '起算点为自验收合格之日', '质保期自验收合格之日起24个月'])(
      '质保期自验收合格起算是正常情形，仍并进来：%s',
      (start) => {
        const items = verifyOf({ ...scanned, warranty_period: `《虚构合同.pdf》第8条（${start}）${tag}` });
        expect(items.map((i) => i.reason)).toEqual([SCANNED_REASON]);
      },
    );

    it('只有一项带类型不明材料的提醒时单独列出，不被扫描那一条盖住', () => {
      const src = `《虚构合同.pdf》第3页盖章页${tag}${note}`;
      const items = verifyOf({ ...scanned, contract_party_b: src });
      expect(items.map((i) => i.reason)).toEqual([src, SCANNED_REASON]);
      expect(keys(items)[0]).toEqual(['contract_party_b']);
    });

    it('几项带类型不明材料的提醒时，同一字段只出现在一条里', () => {
      const src = `《虚构合同.pdf》第3页盖章页${tag}${note}`;
      const items = verifyOf({ ...scanned, contract_party_a: src, contract_party_b: `${src} ` });
      expect(items).toHaveLength(2);
      expect(keys(items).flat().sort()).toEqual([...Object.keys(scanned), 'contract_party_a', 'contract_party_b'].sort());
    });
  });

  it('条款原文这样的长内容只列开头', () => {
    const long = '虚构条款'.repeat(30);
    const fields = { payment_clause_text: { value: long, src: '原文未找到，待核实' } };
    const list = listOf({}, undefined, { ...CASE, contract_unclear: null, extracted_fields: fields } as unknown as CaseState);
    const shown = renderToStaticMarkup(createElement(AttentionPanel, { list, stale: false, onSelect: () => {} }));
    expect(shown).toContain(`：${'虚构条款'.repeat(10)}…`);
    expect(shown).not.toContain(long);
  });

  it('旧后端没有标记：按各自状态列出，一项不少', () => {
    const list = listOf({}, undefined, { ...CASE, contract_unclear: undefined });
    expect(list.unclear).toBeNull();
    expect(list.total).toBe(8);
    expect(keys(list.missing)).toContainEqual(['payment_clause_text', 'court_district']);
  });

  it('页面写出原因与值；重算失败时提示；都处理完时说明没有了', () => {
    const html = (list: ReturnType<typeof listOf>, stale = false) =>
      renderToStaticMarkup(createElement(AttentionPanel, { list, stale, onSelect: () => {} }));
    const shown = html(listOf());
    expect(shown).toContain('材料里有 2 份合同，没有一份的合同编号与审批表对得上');
    expect(shown).toContain('《虚构安装合同.pdf》');
    expect(shown).toContain('：美元');
    expect(shown).not.toContain(RECHECK_FAILED_NOTE);
    expect(html(listOf(), true)).toContain(RECHECK_FAILED_NOTE);
    const done = { ...CASE, validations: [], extracted_fields: { contacts: CASE.extracted_fields.contacts } };
    expect(html(listOf({}, undefined, done as unknown as CaseState))).toContain('没有需处理的');
  });
});

describe('右侧标签', () => {
  afterEach(() => vi.unstubAllGlobals());
  const page = (caseState: CaseState) => {
    vi.stubGlobal('window', { innerWidth: 1440 }); // 布局分档要读窗口宽度
    return renderToStaticMarkup(
      createElement(ReviewStep, {
        caseState,
        edits: {},
        onEditsChange: () => {},
        recheckOutcome: null,
        onRecheckOutcome: () => {},
        onAnswer: async () => {},
        onGenerate: async () => {},
        onBack: () => {},
      }),
    );
  };

  it('审核页写出需处理几项，与字段表一致；断点页只有核对结果', () => {
    const review = page(CASE);
    expect(review).toContain('需处理（8）');
    expect(review).toContain('只看需处理的（8）');
    expect(review).not.toContain('重点提示');
    const pending = { kind: 'conflict', question: '金额对不上', options: [], field_keys: ['total_amount'] };
    const paused = page({ ...CASE, pending } as unknown as CaseState);
    expect(paused).toContain('核对结果');
    expect(paused).toContain('未上传验收报告');
    expect(paused).not.toContain('需处理（');
  });
});
