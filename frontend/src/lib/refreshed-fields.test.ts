// 律师改字段后，系统重新推出的字段当场换进字段表与材料面板（#422）：不当成律师的修改，不覆盖律师改过的行，
// 撤销修改恢复分析时的，失败保留上一次的。数据全部虚构
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import { FieldTable } from '@/components/review/FieldTable';
import { applyEditMap, buildReviewFields, collectEdits, withValidations } from './build-review-fields';
import { changedDraft } from './draft';
import {
  liveValidationsView,
  nextOutcome,
  RECHECK_FAILED_NOTE,
  type RecheckOutcome,
} from './live-validations';
import {
  DERIVED_NOTES,
  materialPanelView,
  panelFieldStatus,
  panelFieldValue,
  refreshedCase,
} from './review-workspace';
import type { CaseState, FieldValue, ValidateResponse, ValidationCheck } from './types';

const BASE: ValidationCheck[] = [];
const ASK_COURT = '文书类型由律师确定、不是仲裁申请书，系统不代为推定，请律师填写「管辖法院（辖区）」，待核实';
const KIND = { document_kind: '民事起诉状' };

// 合同约定仲裁的案件；致送带着旧值的页码、来源文件，用来查换值后有没有留下
const CASE = {
  run_id: 'a'.repeat(32),
  validations: BASE,
  extracted_fields: {
    contract_no: { value: 'XX-虚构-001', src: '《虚构合同.pdf》第1页', page: 1 },
    document_kind: { value: '仲裁申请书', src: '争议条款约定仲裁' },
    court_district: { value: null, src: '合同约定仲裁，改为仲裁申请书' },
    jurisdiction_text: { value: '故申请人向虚构仲裁委员会提请仲裁。', src: '合同约定仲裁' },
    addressee: {
      value: '虚构仲裁委员会',
      src: '《虚构合同.pdf》第9页',
      page: 9,
      source_file: '虚构合同.pdf',
      channel: 'ocr',
    },
  },
  material_locations: {
    addressee: { reason: 'derived', source: 'rule', material: 'b'.repeat(32), page: 9 },
  },
} as unknown as CaseState;

const derived = (value: string | null): FieldValue => ({ value, src: ASK_COURT });
const REFRESHED: ValidateResponse = {
  validations: [],
  refreshed_fields: {
    court_district: derived(null),
    jurisdiction_text: derived('故原告向【待补充】人民法院提起诉讼。'),
    addressee: derived('【待补充】人民法院'),
  },
  refreshed_locations: { addressee: { reason: 'derived', source: 'rule' } },
};

/** 审核页此刻显示的案件与各行 */
function page(edits: Record<string, string>, outcome: RecheckOutcome | null) {
  const live = liveValidationsView(BASE, edits, outcome);
  const caseState = refreshedCase(CASE, edits, live.refreshed);
  const rows = buildReviewFields(CASE.extracted_fields, BASE).map((r) =>
    r.key in edits ? { ...r, editedValue: edits[r.key] } : r,
  );
  const shown = withValidations(rows, caseState.extracted_fields, live.validations);
  const row = (key: string) => shown.find((r) => r.key === key);
  return { live, caseState, rows, shown, row };
}

const DONE = nextOutcome(null, BASE, REFRESHED);

describe('重新推出的字段换进字段表', () => {
  it('仲裁改成民事起诉状：管辖三行的值、出处、状态一起换，旧页码与来源文件不留下，其他行不动', () => {
    const { row, rows } = page(KIND, DONE);
    expect(row('jurisdiction_text')).toMatchObject({
      value: '故原告向【待补充】人民法院提起诉讼。',
      src: ASK_COURT,
      status: 'ocr_uncertain',
    });
    expect(row('court_district')).toMatchObject({ value: null, src: ASK_COURT, status: 'missing' });
    expect(row('addressee')).toMatchObject({
      value: '【待补充】人民法院',
      src: ASK_COURT,
      page: null,
      source_file: null,
      channel: undefined,
    });
    expect(row('contract_no')).toEqual(rows.find((r) => r.key === 'contract_no'));

    const html = renderToStaticMarkup(
      createElement(FieldTable, {
        extractedFields: CASE.extracted_fields,
        currentFields: page(KIND, DONE).caseState.extracted_fields,
        initialEdits: KIND,
        selectedKey: null,
        onSelect: () => {},
      }),
    );
    expect(html).toContain('故原告向【待补充】人民法院提起诉讼。');
    expect(html).toContain('请律师填写「管辖法院（辖区）」');
    expect(html).not.toContain('虚构仲裁委员会');
    expect(html).not.toContain('材料第 9 页');
  });

  it('不当成律师的修改：保存与提交的内容和刷新前一样', () => {
    const { shown } = page(KIND, DONE);
    expect(collectEdits(shown)).toEqual(KIND);
    const submitted = applyEditMap(CASE.extracted_fields, collectEdits(shown));
    expect(submitted.addressee).toEqual(CASE.extracted_fields.addressee);
    expect(submitted.document_kind?.value).toBe('民事起诉状');
  });

  it('律师改过的行不被覆盖：重算还没回来时，上一次结果里的同一项也不用', () => {
    const edits = { ...KIND, addressee: '虚构法院' };
    const { row, caseState } = page(edits, DONE);
    expect(row('addressee')).toMatchObject({ editedValue: '虚构法院', status: 'normal' });
    expect(row('addressee')?.src).toBe('《虚构合同.pdf》第9页');
    expect(caseState.extracted_fields.addressee).toBe(CASE.extracted_fields.addressee);
    // 材料面板仍显示系统原来取的位置，注明已修改
    const view = materialPanelView({ caseState, edits, selectedKey: 'addressee' });
    expect(view).toMatchObject({ kind: 'page', page: 9, notes: ['已修改为 虚构法院'] });
  });

  it('律师填上辖区：【待补充】消失', () => {
    const edits = { ...KIND, court_district: '南京市雨花台区' };
    const outcome = nextOutcome(DONE, BASE, {
      validations: [],
      refreshed_fields: { addressee: derived('南京市雨花台区人民法院') },
    });
    expect(page(edits, outcome).row('addressee')?.value).toBe('南京市雨花台区人民法院');
    expect(page(edits, outcome).row('court_district')).toMatchObject({
      editedValue: '南京市雨花台区',
      status: 'normal',
    });
  });

  it('撤销全部修改：恢复分析时的值', () => {
    const { shown, rows, caseState } = page({}, DONE);
    expect(shown).toEqual(rows);
    expect(caseState).toBe(CASE);
  });

  it('重算失败：没成功过的显示分析时的，成功过的保留上一次的，都标可能不是最新', () => {
    const never = page(KIND, nextOutcome(null, BASE, null));
    expect(never.live.stale).toBe(true);
    expect(never.row('addressee')?.value).toBe('虚构仲裁委员会');
    const later = page(KIND, nextOutcome(DONE, BASE, null));
    expect(later.live.stale).toBe(true);
    expect(later.row('addressee')?.value).toBe('【待补充】人民法院');
  });

  it('重算失败的提示在字段表工具栏也显示：律师点了字段、侧栏切到材料时仍看得到', () => {
    const table = (stale: boolean) =>
      renderToStaticMarkup(
        createElement(FieldTable, {
          extractedFields: CASE.extracted_fields,
          currentFields: CASE.extracted_fields,
          stale,
          selectedKey: null,
          onSelect: () => {},
        }),
      );
    expect(table(true)).toContain(`role="status"`);
    expect(table(true)).toContain(RECHECK_FAILED_NOTE);
    expect(RECHECK_FAILED_NOTE).toContain('校验结果和系统推出的字段可能不是最新');
    expect(table(false)).not.toContain(RECHECK_FAILED_NOTE);
  });

  it('旧后端没有返回、换了案件的旧结果：显示分析时的', () => {
    expect(page(KIND, nextOutcome(null, BASE, { validations: [] })).caseState).toBe(CASE);
    expect(page(KIND, nextOutcome(null, [], REFRESHED)).caseState).toBe(CASE);
  });
});

describe('材料面板与左侧那一行一致', () => {
  it('值、状态、材料定位都按重新推出的显示，不再跳到旧值的页', () => {
    const { caseState, row } = page(KIND, DONE);
    const input = { caseState, edits: KIND, selectedKey: 'addressee' };
    expect(panelFieldValue(input)).toBe(row('addressee')?.value);
    expect(panelFieldStatus({ ...input, validations: [] })).toBe(row('addressee')?.status);
    expect(materialPanelView(input)).toMatchObject({ kind: 'empty', message: DERIVED_NOTES.rule });
  });
});

describe('没有新的材料定位', () => {
  const conflict = { reason: 'conflict' as const, sources: [] };
  const located = (reason: 'conflict' | 'derived') => {
    const outcome = { ...REFRESHED, refreshed_locations: {} };
    const old = reason === 'conflict' ? conflict : CASE.material_locations?.addressee;
    const state = { ...CASE, material_locations: old && { addressee: old } };
    return refreshedCase(state, KIND, outcome).material_locations?.addressee;
  };

  it('冲突的沿用分析时的来源列表，其余的不再指着旧值的页', () => {
    expect(located('conflict')).toBe(conflict);
    expect(located('derived')).toBeUndefined();
  });
});

describe('正在编辑时被刷新', () => {
  it('没动过就关上：不把旧值存成律师的修改；改过的照存', () => {
    expect(changedDraft('虚构仲裁委员会', '虚构仲裁委员会')).toBeNull();
    expect(changedDraft('虚构仲裁委员会', '虚构法院')).toBe('虚构法院');
    expect(changedDraft('虚构仲裁委员会', '')).toBe('');
  });
});
