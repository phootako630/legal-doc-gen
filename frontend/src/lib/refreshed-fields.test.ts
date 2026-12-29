// 律师改字段后，系统重新推出的字段当场换进字段表与材料面板（#422）：不当成律师的修改，不覆盖律师改过的行，
// 撤销修改恢复分析时的，失败保留上一次的；律师改了重新推出的字段，来源是按其他修改推出的，
// 切换页面回来、刷新网页后也是（#541）。数据全部虚构
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { FieldTable } from '@/components/review/FieldTable';
import { ReviewStep } from '@/components/review/ReviewStep';
import {
  applyEditMap,
  buildReviewFields,
  collectEdits,
  LAWYER_EDIT_SRC,
  withValidations,
} from './build-review-fields';
import { changedDraft } from './draft';
import {
  liveValidationsView,
  nextOutcome,
  RECHECK_FAILED_NOTE,
  type RecheckOutcome,
} from './live-validations';
import {
  DERIVED_BLANK_NOTE,
  DERIVED_NOTES,
  materialPanelView,
  panelFieldSource,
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
  const caseState = refreshedCase(CASE, live.refreshed);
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
        analyzedValidations: BASE,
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

  it('律师改过的行，值不被覆盖：重算还没回来时，上一次结果里的同一项的值也不用', () => {
    const edits = { ...KIND, addressee: '虚构法院' };
    const { row, caseState } = page(edits, DONE);
    expect(row('addressee')).toMatchObject({ editedValue: '虚构法院', status: 'normal' });
    const input = { caseState, edits, selectedKey: 'addressee' };
    expect(panelFieldValue(input)).toBe('虚构法院');
    expect(materialPanelView(input)).toMatchObject({ notes: ['已修改为 虚构法院'] });
  });

  it('律师填上辖区：【待补充】消失', () => {
    const edits = { ...KIND, court_district: '南京市雨花台区' };
    const fresh: ValidateResponse = {
      validations: [],
      refreshed_fields: { addressee: derived('南京市雨花台区人民法院') },
    };
    const outcome = nextOutcome(DONE, BASE, fresh);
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
          analyzedValidations: BASE,
          stale,
          selectedKey: null,
          onSelect: () => {},
        }),
      );
    expect(table(true)).toContain(`role="status"`);
    expect(table(true)).toContain(RECHECK_FAILED_NOTE);
    expect(RECHECK_FAILED_NOTE).toContain('核对结果和系统推出的内容可能不是最新');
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

  it('清空依据后推不出（#581）：提示不再说「推出」，指向的来源写着原因；律师改过这一项也一样', () => {
    const src = '合同约定仲裁，管辖法院留空';
    const blank = { addressee: { value: null, src } };
    const at = REFRESHED.refreshed_locations;
    const none = { validations: [], refreshed_fields: {}, refreshed_locations: {} };
    const cases: [Record<string, string>, ValidateResponse][] = [
      [KIND, { ...none, refreshed_fields: blank, refreshed_locations: at }],
      [
        { ...KIND, addressee: '虚构法院' },
        { ...none, edited_refreshed_fields: blank, edited_refreshed_locations: at },
      ],
    ];
    for (const [edits, fresh] of cases) {
      const { caseState } = page(edits, nextOutcome(null, BASE, fresh));
      const input = { caseState, edits, selectedKey: 'addressee' };
      expect(materialPanelView(input)).toMatchObject({ kind: 'empty', message: DERIVED_BLANK_NOTE });
      expect(panelFieldSource(input)).toBe(src);
    }
  });
});

// 律师先改文书类型，系统重新推出致送并给了新来源（补充协议第 5 页）；律师再改致送，之后后端把致送的新来源
// 放在 edited_* 里返回（#541），刷新网页后第一次重算也一样
describe('律师改了重新推出的字段：来源是按其他修改推出的', () => {
  const NEW_SRC = '《虚构补充协议.pdf》第5页';
  const JURISDICTION = { jurisdiction_text: derived('故原告向虚构市人民法院提起诉讼。') };
  const addressee: FieldValue = {
    value: '虚构区人民法院',
    src: NEW_SRC,
    page: 5,
    source_file: '虚构补充协议.pdf',
  };
  const addresseeAt: CaseState['material_locations'] = {
    addressee: { reason: 'derived', source: 'rule', material: 'c'.repeat(32), page: 5 },
  };
  /** 律师还没改致送时的重算响应 */
  const MOVED: ValidateResponse = {
    validations: [],
    refreshed_fields: { ...JURISDICTION, addressee },
    refreshed_locations: addresseeAt,
  };
  const BOTH = { ...KIND, addressee: '虚构市人民法院' };
  /** 律师改过致送后的重算响应 */
  const EDITED: ValidateResponse = {
    validations: [],
    refreshed_fields: JURISDICTION,
    refreshed_locations: {},
    edited_refreshed_fields: { addressee },
    edited_refreshed_locations: addresseeAt,
  };
  /** 按其他修改推出来与分析时一样（没重推过、律师把文书类型改了回去）：edited_* 里没有它 */
  const SAME: ValidateResponse = { ...EDITED, edited_refreshed_fields: {}, edited_refreshed_locations: {} };
  const moved = nextOutcome(null, BASE, MOVED);
  const rechecked = nextOutcome(moved, BASE, EDITED);

  function source(edits: Record<string, string>, outcome: RecheckOutcome | null) {
    const { row, caseState } = page(edits, outcome);
    const view = materialPanelView({ caseState, edits, selectedKey: 'addressee' });
    const { src, page: rowPage, source_file, editedValue } = row('addressee')!;
    const at = view.kind === 'page' ? { url: view.materialUrl, page: view.page } : view.kind;
    return { src, rowPage, source_file, editedValue, at };
  }
  const at = (material: string, n: number) => ({
    url: `/api/case/${CASE.run_id}/material/${material.repeat(32)}`,
    page: n,
  });
  const AT_NEW = { src: NEW_SRC, rowPage: 5, source_file: '虚构补充协议.pdf', at: at('c', 5) };
  const AT_OLD = {
    src: '《虚构合同.pdf》第9页',
    rowPage: 9,
    source_file: '虚构合同.pdf',
    at: at('b', 9),
  };

  it.each([
    ['刚改完、重算还没回来', moved],
    ['重算返回后', rechecked],
    ['刷新网页后第一次重算返回', nextOutcome(null, BASE, EDITED)],
    ['重算失败', nextOutcome(rechecked, BASE, null)],
    ['失败后又成功', nextOutcome(nextOutcome(moved, BASE, null), BASE, EDITED)],
  ])('%s：材料面板与「来源」一栏都是新来源，值是律师改的', (_, outcome) => {
    expect(source(BOTH, outcome)).toEqual({ ...AT_NEW, editedValue: '虚构市人民法院' });
  });

  it('刷新网页后重算还没返回、或失败：先显示分析时的', () => {
    expect(source(BOTH, null)).toMatchObject(AT_OLD);
    expect(source(BOTH, nextOutcome(null, BASE, null))).toMatchObject(AT_OLD);
  });

  it('推出来与分析时一样：显示分析时的来源，之前重算过没有都一样', () => {
    for (const previous of [null, moved, rechecked]) {
      expect(source(BOTH, nextOutcome(previous, BASE, SAME))).toEqual({
        ...AT_OLD,
        editedValue: '虚构市人民法院',
      });
    }
  });

  it('其他字段照新响应刷新；系统推出的致送不当成当前的值，保存与提交的仍是分析结果加律师修改', () => {
    const { row, shown, caseState } = page(BOTH, rechecked);
    expect(row('jurisdiction_text')?.value).toBe('故原告向虚构市人民法院提起诉讼。');
    expect(panelFieldValue({ caseState, edits: BOTH, selectedKey: 'addressee' })).toBe(
      '虚构市人民法院',
    );
    expect(collectEdits(shown)).toEqual(BOTH);
    const submitted = applyEditMap(CASE.extracted_fields, collectEdits(shown));
    expect(submitted.addressee).toMatchObject({ value: '虚构市人民法院', src: LAWYER_EDIT_SRC });
    expect(submitted.jurisdiction_text).toEqual(CASE.extracted_fields.jurisdiction_text);
  });

  it('只撤销对它的修改：恢复成当前重新推出的；全部撤销：恢复分析时的', () => {
    const back = nextOutcome(rechecked, BASE, MOVED);
    expect(source(KIND, back)).toEqual({ ...AT_NEW, editedValue: undefined });
    expect(page(KIND, back).row('addressee')?.value).toBe('虚构区人民法院');
    expect(source({}, rechecked)).toEqual({ ...AT_OLD, editedValue: undefined });
  });

  it('别的分析结果上的重算作废', () => {
    expect(source(BOTH, nextOutcome(rechecked, [], EDITED))).toMatchObject(AT_OLD);
    const other = nextOutcome({ ...rechecked, base: [] }, BASE, SAME);
    expect(source(BOTH, other)).toMatchObject(AT_OLD);
  });

  // 切换页面、从预览页返回时审核页重新挂载：这里渲染的就是重新挂载后、新的重算还没发出时的样子
  describe('审核页重新挂载', () => {
    afterEach(() => vi.unstubAllGlobals());
    const remounted = (recheckOutcome: RecheckOutcome | null) => {
      vi.stubGlobal('window', { innerWidth: 1440 }); // 布局分档要读窗口宽度
      return renderToStaticMarkup(
        createElement(ReviewStep, {
          caseState: { ...CASE, validation_report: '', highlight_list: '' },
          edits: BOTH,
          onEditsChange: () => {},
          recheckOutcome,
          onRecheckOutcome: () => {},
          onAnswer: async () => {},
          onGenerate: async () => {},
          onBack: () => {},
        }),
      );
    };

    it('还没重算就显示上一次的新来源，值是律师改的；上一次失败的照样提示', () => {
      const html = remounted(rechecked);
      expect(html).toContain('虚构补充协议.pdf');
      expect(html).toContain('虚构市人民法院');
      expect(html).not.toContain('虚构合同.pdf》第9页');
      expect(html).not.toContain(RECHECK_FAILED_NOTE);

      const failed = remounted(nextOutcome(rechecked, BASE, null));
      expect(failed).toContain('虚构补充协议.pdf');
      expect(failed).toContain(RECHECK_FAILED_NOTE);
    });

    it('别的分析结果上的重算不用，显示本案分析时的来源', () => {
      const html = remounted({ ...rechecked, base: [] });
      expect(html).not.toContain('虚构补充协议.pdf');
      expect(html).toContain('虚构合同.pdf');
    });
  });

  it('重新推出时没有新定位：律师改了以后也不指着旧值的页', () => {
    const outcome = nextOutcome(null, BASE, { ...EDITED, edited_refreshed_locations: {} });
    expect(source(BOTH, outcome)).toMatchObject({ src: NEW_SRC, rowPage: 5, at: 'empty' });
  });
});

describe('没有新的材料定位', () => {
  const conflict = { reason: 'conflict' as const, sources: [] };
  const located = (reason: 'conflict' | 'derived') => {
    const outcome = { ...REFRESHED, refreshed_locations: {} };
    const old = reason === 'conflict' ? conflict : CASE.material_locations?.addressee;
    const state = { ...CASE, material_locations: old && { addressee: old } };
    return refreshedCase(state, outcome).material_locations?.addressee;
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
