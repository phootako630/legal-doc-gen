// 「补充材料后有变化」：列哪些、怎么写、哪几栏能「改用新值」；断点重新问时写明之前定的值。数据全部虚构
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ReviewStep } from '@/components/review/ReviewStep';
import { newValues, previousAnswer, shownChanges } from './supplement-changes';
import type { CaseState, PendingDecision, SupplementChange } from './types';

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
const EDITS = { contract_no: '虚构-改', project_site: '' };

describe('列出的变化', () => {
  it('审核页不显示的字段不列；顺序不变，律师改过的在前', () => {
    const rows = shownChanges({ supplement_changes: CHANGES }, EDITS);
    expect(rows.map((r) => r.key)).toEqual(['contract_no', 'project_site', 'elevator_qty', 'acceptance_latest_date']);
    expect(rows[0]).toMatchObject({ label: '合同编号', before: '虚构-001', after: '虚构-002', lawyer: '虚构-改' });
    expect(rows[1].lawyer).toBe(''); // 清空过也是改过
    expect(rows[2].lawyer).toBeNull();
    expect(rows[3]).toMatchObject({ before: '（空）', after: '2024年1月2日' });
    expect(shownChanges({}, {})).toEqual([]);
  });

  it('改用新值以后，仍列出变化，不再说按律师改的；没列在变化里的修改不影响', () => {
    const rows = shownChanges({ supplement_changes: CHANGES }, { project_site: '', elevator_qty: '4' });
    expect(rows[0].lawyer).toBeNull();
    expect(rows[2].lawyer).toBeNull();
  });

  it('只有律师改过（含清空过）的几栏给「改用新值」', () => {
    expect(newValues(CHANGES)).toEqual({ contract_no: '虚构-002', project_site: '虚构路2号' });
    expect(newValues([change('contract_no', { new: null, lawyer_value: '改' })])).toEqual({ contract_no: '（空）' });
    expect(newValues(undefined)).toEqual({});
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

  const page = (over: Partial<CaseState> = {}, edits: Record<string, string> = EDITS, onSupplement?: () => void) =>
    renderToStaticMarkup(
      createElement(ReviewStep, {
        caseState: { ...CASE, ...over },
        edits,
        onEditsChange: () => {},
        recheckOutcome: null,
        onRecheckOutcome: () => {},
        onAnswer: async () => {},
        onGenerate: async () => {},
        onBack: () => {},
        onSupplement,
      }),
    );
  const count = (html: string, text: string) => html.split(text).length - 1;

  it('单独一组，写明补充前后的值；律师改过的那一栏给「改用新值」，改用以后就没有了', () => {
    const html = page();
    expect(html).toContain('补充材料后有变化');
    expect(html).toContain('虚构-001');
    expect(html).not.toContain(HIDDEN.key);
    expect(count(html, '>改用新值<')).toBe(2);
    expect(count(page({}, { project_site: '' }), '>改用新值<')).toBe(1);
    expect(page({ supplement_changes: [] }, {})).not.toContain('补充材料后有变化');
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
