// 「重新分析后有变化」：列哪些、怎么写、哪几栏能「改用新值」；断点重新问时写明之前定的值。数据全部虚构
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { CaseContract } from '@/components/review/CaseContract';
import { ReviewStep } from '@/components/review/ReviewStep';
import type { RecheckOutcome } from './live-validations';
import { editsToCheck, newValueKeys, previousAnswer, shownChanges } from './supplement-changes';
import type { CaseState, ContractAnswer, ExtractedFields, PendingDecision, SupplementChange } from './types';

const change = (key: string, over: Partial<SupplementChange> = {}): SupplementChange => ({
  key,
  old: '3',
  new: '5',
  lawyer_value: null,
  ...over,
});
const EDITED = change('contract_no', { old: '虚构-001', new: '虚构-002', lawyer_value: '虚构-改' });
const CLEARED = change('project_site', { old: '虚构路1号', new: '虚构路2号', lawyer_value: '' });
const PLAIN = change('elevator_qty');
const HIDDEN = change('某个审核页不显示的字段');
const CHANGES = [EDITED, CLEARED, HIDDEN, PLAIN, change('acceptance_latest_date', { old: null, new: '2024年1月2日' })];
/** 补充后的分析结果里有这几栏 */
const fieldsOf = (...keys: string[]) =>
  Object.fromEntries(keys.map((k) => [k, { value: '虚构', src: '' }])) as unknown as ExtractedFields;
const LISTED = { supplement_changes: CHANGES, extracted_fields: fieldsOf('contract_no', 'project_site', 'elevator_qty') };
const EDITS = { contract_no: '虚构-改', project_site: '' };

describe('列出的变化', () => {
  it('审核页不显示的字段不列；顺序不变，律师改过的在前', () => {
    const rows = shownChanges(LISTED, EDITS);
    expect(rows.map((r) => r.key)).toEqual(['contract_no', 'project_site', 'elevator_qty', 'acceptance_latest_date']);
    expect(rows[0]).toMatchObject({ label: '合同编号', before: '虚构-001', after: '虚构-002', lawyer: '虚构-改' });
    expect(rows[1].lawyer).toBe(''); // 清空过也是改过
    expect(rows[2].lawyer).toBeNull();
    expect(rows[3]).toMatchObject({ before: '（空）', after: '2024年1月2日' });
    expect(shownChanges({ extracted_fields: fieldsOf() }, {})).toEqual([]);
  });

  it('改用新值以后，仍列出变化，不再说按律师改的；没列在变化里的修改不影响', () => {
    const rows = shownChanges(LISTED, { project_site: '', elevator_qty: '4' });
    expect(rows[0].lawyer).toBeNull();
    expect(rows[2].lawyer).toBeNull();
  });

  it('只有律师改过（含清空过）的几栏给「改用新值」', () => {
    expect([...newValueKeys(CHANGES)]).toEqual(['contract_no', 'project_site']);
    expect(newValueKeys(undefined).size).toBe(0);
  });

  it('字段表里有没有这一行：结果里没有、律师也没改过的没有；联系人总有', () => {
    const changes = [EDITED, PLAIN, change('contacts')];
    const has = (edits: Record<string, string>) =>
      shownChanges({ supplement_changes: changes, extracted_fields: fieldsOf('elevator_qty') }, edits).map((r) => r.hasRow);
    expect(has({ contract_no: '虚构-改' })).toEqual([true, true, true]);
    expect(has({})).toEqual([false, true, true]);
  });
});

it('断点重新问：写明之前定的值，空串是当时留空，第一次问的不写', () => {
  expect(previousAnswer({ elevator_qty: '3' }, 'elevator_qty')).toBe('您之前定的是：3');
  expect(previousAnswer({ elevator_qty: '' }, 'elevator_qty')).toContain('当时留空');
  expect(previousAnswer({ elevator_qty: '3' }, 'payable_ratio')).toBeNull();
  expect(previousAnswer(undefined, 'elevator_qty')).toBeNull();
});

describe('审核页和断点页', () => {
  beforeEach(() => vi.stubGlobal('window', { innerWidth: 1440 }));
  afterEach(() => vi.unstubAllGlobals());

  const CASE = {
    run_id: 'a'.repeat(32),
    validations: [],
    pending: null,
    supplement_changes: CHANGES,
    extracted_fields: {
      contacts: [{ name: { value: '虚构联系人' }, phone: { value: '000' } }],
      contract_no: { value: '虚构-002', src: '《虚构合同.pdf》' },
      project_site: { value: '虚构路2号', src: '《虚构合同.pdf》' },
      elevator_qty: { value: '5', src: '《虚构报告.pdf》' },
    },
  } as unknown as CaseState;

  const page = (
    over: Partial<CaseState> = {},
    edits: Record<string, string> = EDITS,
    onSupplement?: () => void,
    recheckOutcome: RecheckOutcome | null = null,
    onRechoose?: () => void,
  ) =>
    renderToStaticMarkup(
      createElement(ReviewStep, {
        caseState: { ...CASE, ...over },
        edits,
        onEditsChange: () => {},
        recheckOutcome,
        onRecheckOutcome: () => {},
        onAnswer: async () => {},
        onGenerate: async () => {},
        onBack: () => {},
        onSupplement,
        onRechoose,
      }),
    );
  const count = (html: string, text: string) => html.split(text).length - 1;

  it('单独一组，写明重新分析前后的值；律师改过的那一栏给「改用新值」，改用以后就没有了', () => {
    const html = page();
    expect(html).toContain('重新分析后有变化');
    expect(html).toContain('虚构-001');
    expect(html).not.toContain(HIDDEN.key);
    expect(count(html, '>改用新值<')).toBe(2);
    expect(count(page({}, { project_site: '' }), '>改用新值<')).toBe(1);
    expect(page({ supplement_changes: [] }, {})).not.toContain('重新分析后有变化');
  });

  it('写明当时选的本案合同，旁边能改选；没问过这一题的不显示', () => {
    const contract_choice: ContractAnswer = {
      choice: 'main_orders',
      contract: '虚构主合同.pdf',
      orders: ['虚构订单.pdf'],
    };
    const text = '一份主合同加几张订单（主合同《虚构主合同.pdf》，订单《虚构订单.pdf》）';
    const html = page({ contract_choice }, {}, undefined, null, () => {});
    expect(html).toContain(text);
    expect(html).toContain('>改选</button>');
    for (const unasked of [null, undefined]) {
      const never = page({ contract_choice: unasked }, {}, undefined, null, () => {});
      expect(never).not.toContain('本案合同：');
      expect(never).not.toContain('改选');
    }
  });

  it('改选之前改过的几栏，在页面上方叫律师核对；后来又改了的、改用新值的不再列', () => {
    const before = { contract_no: '虚构-改', project_site: '', 某个审核页不显示的字段: 'x' };
    expect(editsToCheck({ edits_before_choice: before }, before)).toEqual([
      { key: 'contract_no', label: '合同编号' },
      { key: 'project_site', label: expect.any(String) },
    ]);
    expect(editsToCheck({ edits_before_choice: before }, { contract_no: '虚构-再改' })).toEqual([]);
    expect(editsToCheck({}, EDITS)).toEqual([]);
    const over = { contract_choice: { choice: 'unsure' as const }, edits_before_choice: before };
    expect(page(over)).toContain('请核对是否适用于现在的本案合同');
    expect(page(over, {})).not.toContain('请核对是否适用于现在的本案合同');
  });

  it('改选后又补充材料、不再需要选合同：没有「本案合同」那一行，要核对的栏照样列', () => {
    const contract = (over: Partial<CaseState>, edits = EDITS) =>
      renderToStaticMarkup(
        createElement(CaseContract, { caseState: { ...CASE, ...over }, edits, disabled: false, onSelect: () => {} }),
      );
    const edits_before_choice = { contract_no: '虚构-改' };
    const said = '改选本案合同之前您改过这几栏，仍按您改的，请核对是否适用于现在的本案合同：';
    for (const contract_choice of [null, undefined]) {
      const html = contract({ contract_choice, edits_before_choice });
      expect(html).toContain(said);
      expect(html).toContain('>合同编号</button>');
      expect(html).not.toContain('>本案合同：');
      expect(html).not.toContain('>改选</button>');
      expect(contract({ contract_choice, edits_before_choice }, {} as typeof EDITS)).toBe('');
      expect(contract({ contract_choice })).toBe('');
    }
    const chosen = contract({ contract_choice: { choice: 'unsure' }, edits_before_choice });
    expect(chosen).toContain('>本案合同：</span>不确定');
    expect(chosen).toContain(said);
  });

  it('「改用新值」写的是按律师其他修改重算后的值，不是补充那一刻的；空的写「（空）」', () => {
    const recalculated = (value: string | null): RecheckOutcome => ({
      base: CASE.validations,
      validations: [],
      failed: false,
      refreshed: { edited_refreshed_fields: { contract_no: { value, src: '重算' } } },
    });
    const offered = (html: string) => /改用后的值：<\/span>([^<]*)/.exec(html)?.[1];
    expect(offered(page())).toBe('虚构-002');
    expect(offered(page({}, EDITS, undefined, recalculated('虚构-003')))).toBe('虚构-003');
    expect(offered(page({}, EDITS, undefined, recalculated(null)))).toBe('（空）');
  });

  it('补充后没有这一栏：律师改过的照样有一行，能改用新值；没改过的名称不给链接', () => {
    const gone = change('contract_install_amount', { old: '100000', new: null, lawyer_value: '120000' });
    const edits = { contract_install_amount: '120000' };
    const html = page({ supplement_changes: [gone] }, edits);
    expect(html).toContain('反馈问题：一体化合同安装款');
    expect(count(html, '>改用新值<')).toBe(1);
    expect(html).toContain('>一体化合同安装款</button>');
    const after = page({ supplement_changes: [gone] }, {});
    expect(after).not.toContain('反馈问题：一体化合同安装款');
    expect(after).toContain('>一体化合同安装款</p>');
    expect(after).not.toContain('>一体化合同安装款</button>');
  });

  it('不改「需处理」的项数，也不说「没有需处理的」', () => {
    expect(page({}, {})).toContain('需处理（0）');
    expect(page({}, {})).not.toContain('没有需处理的');
  });

  const button = '>补充材料</button>';
  it('能补充的案件才有「补充材料」按钮，没有按钮的不叫律师去点', () => {
    const empty = { extracted_fields: { contacts: [] }, supplement_changes: [] } as unknown as Partial<CaseState>;
    const open = () => {};
    expect(count(page(empty, {}, open), button)).toBe(1);
    expect(page(empty, {}, open)).toContain('点「补充材料」，加上缺的');
    expect(page(empty, {})).not.toContain('补充材料');
    expect(page(empty, {})).toContain('再新建案件，重新上传全部材料');
  });

  const pending = (over: Partial<PendingDecision>) =>
    ({
      pending: { kind: 'confirm', question: '写几台？', options: ['3', '5'], field_keys: ['elevator_qty'], ...over },
    }) as Partial<CaseState>;

  it('断点页：有按钮；重新问的写明之前定的值，不填进输入框', () => {
    const html = page(pending({ previous_values: { elevator_qty: '4' } }), {}, () => {});
    expect(count(html, button)).toBe(1);
    expect(html).toContain('您之前定的是：4');
    expect(html).not.toContain('value="4"');
    expect(page(pending({}), {}, () => {})).not.toContain('您之前');
  });

  it('材料缺失：引导律师补充材料；不能补充的才叫律师新建案件', () => {
    const missing = pending({ kind: 'missing', question: '缺少审批表' });
    expect(count(page(missing, {}, () => {}), button)).toBe(1);
    expect(page(missing, {}, () => {})).not.toContain('重新上传全部材料');
    expect(page(missing, {})).toContain('重新上传全部材料');
  });
});
