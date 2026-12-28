// Word 材料（#247）：材料面板显示系统读出的文字并标出字段值位置。视图模型的 Word 分支与标出位置的切分。数据全部虚构
import { describe, expect, it } from 'vitest';
import { materialPanelView, missingFieldPageView } from './review-workspace';
import { splitAtMark } from './word-material';
import type { CaseState, MaterialLocation } from './types';

const RUN_ID = 'a'.repeat(32);
const WORD = 'c'.repeat(32);
const TEXT_URL = `/api/case/${RUN_ID}/material/${WORD}/text`;
const NOTE = 'Word 材料显示的是系统读出的文字，排版、表格线、签章以原文件为准';

function viewOf(loc: MaterialLocation) {
  const caseState: Pick<CaseState, 'run_id' | 'material_locations'> = {
    run_id: RUN_ID,
    material_locations: { install_address: loc },
  };
  return materialPanelView({ caseState, edits: {}, selectedKey: 'install_address' });
}

describe('materialPanelView：出处是 Word 的字段', () => {
  it('逐字命中 → 显示 Word 文字（取文字的地址），标出锚定的那一处，顶部说明以原文件为准', () => {
    const view = viewOf({
      material: WORD,
      page: 1,
      reason: 'normal',
      boxes: [],
      word: { mark: { start: 5, end: 12 }, others: 0, unmarked: null },
    });
    expect(view).toStrictEqual({
      kind: 'page',
      fieldKey: 'install_address',
      materialUrl: TEXT_URL,
      page: 1,
      word: { note: NOTE, mark: { start: 5, end: 12 } },
    });
  });

  it('同一片段出现多处 → 仍只标锚定那一处，说明层写「文中另有 N 处相同文字」', () => {
    const view = viewOf({
      material: WORD,
      page: 1,
      reason: 'ocr_uncertain',
      word: { mark: { start: 3, end: 8 }, others: 2, unmarked: null },
    });
    expect(view).toMatchObject({
      kind: 'page',
      word: { note: NOTE, mark: { start: 3, end: 8 } },
      notes: ['文中另有 2 处相同文字，高亮的是系统取的那一处，请核对'],
    });
    expect(view).not.toHaveProperty('notice');
  });

  it('等价命中（金额、日期写法不同）→ 只显示文字、不标，说明层写写法不同（同 #256 的类别，说「文中」）', () => {
    const view = viewOf({
      material: WORD,
      page: 1,
      reason: 'normal',
      word: { mark: null, others: 0, unmarked: 'equivalent' },
    });
    expect(view).toStrictEqual({
      kind: 'page',
      fieldKey: 'install_address',
      materialUrl: TEXT_URL,
      page: 1,
      word: { note: NOTE },
      notes: ['原文写法与左侧内容不同，未标出位置，请在文中核对'],
    });
  });

  it('字面命中却没能标出 → 说明未能标出位置', () => {
    const view = viewOf({
      material: WORD,
      page: 1,
      reason: 'normal',
      word: { mark: null, others: 0, unmarked: 'not_located' },
    });
    expect(view).toMatchObject({ notes: ['未能在文中标出位置，请在文中核对'] });
    expect(view).not.toHaveProperty('notice');
  });

  it('原文未找到 → 显示 Word 文字、不标，提示这份材料里没找到这个值', () => {
    const view = viewOf({
      material: WORD,
      page: 1,
      reason: 'not_found',
      boxes: [],
      word: { mark: null, others: 0, unmarked: null },
    });
    expect(view).toStrictEqual({
      kind: 'page',
      fieldKey: 'install_address',
      materialUrl: TEXT_URL,
      page: 1,
      word: { note: NOTE },
      notice: '系统在这份材料里没有找到这个值，请核对',
    });
  });

  it('原文未找到时后端万一给了位置也不标', () => {
    const view = viewOf({
      material: WORD,
      page: 1,
      reason: 'not_found',
      word: { mark: { start: 0, end: 2 }, others: 1, unmarked: null },
    });
    expect(view).toMatchObject({ word: { note: NOTE } });
    expect(view).not.toHaveProperty('word.mark');
    expect(view).not.toHaveProperty('notes');
  });
});

describe('缺失字段的材料列表里的 Word', () => {
  const missing = () => {
    const caseState: Pick<CaseState, 'run_id' | 'material_locations'> = {
      run_id: RUN_ID,
      material_locations: {
        contract_title: {
          reason: 'missing',
          materials: [{ name: '虚构安装合同.docx', material: WORD, read: [1], unread: [], word: true }],
        },
      },
    };
    const view = materialPanelView({ caseState, edits: {}, selectedKey: 'contract_title' });
    if (view.kind !== 'missing') throw new Error('应为缺失视图');
    return view;
  };

  it('Word 能打开：给取文字的地址，不标「无法在线打开」', () => {
    expect(missing().materials).toStrictEqual([
      { name: '虚构安装合同.docx', materialUrl: TEXT_URL, read: [1], unread: [], word: true },
    ]);
  });

  it('点 Word 的页码 → 显示 Word 文字，不标位置、不提示', () => {
    const view = missing();
    expect(missingFieldPageView(view, TEXT_URL, 1, true)).toStrictEqual({
      kind: 'page',
      fieldKey: 'contract_title',
      materialUrl: TEXT_URL,
      page: 1,
      word: { note: NOTE },
    });
  });
});

describe('splitAtMark', () => {
  it('按标出的位置把文字切成前、标出、后三段', () => {
    expect(splitAtMark('合同编号：WT01\n乙方', { start: 5, end: 9 })).toEqual({
      before: '合同编号：',
      marked: 'WT01',
      after: '\n乙方',
    });
  });

  it('按 UTF-16 下标切：扩展区汉字占两个单位', () => {
    expect(splitAtMark('𠀀虚构公司', { start: 2, end: 6 })?.marked).toBe('虚构公司');
  });

  it('没有标出、位置越界或为空 → 不切（只显示文字）', () => {
    expect(splitAtMark('虚构公司', undefined)).toBeNull();
    expect(splitAtMark('虚构公司', { start: 2, end: 9 })).toBeNull();
    expect(splitAtMark('虚构公司', { start: 2, end: 2 })).toBeNull();
    expect(splitAtMark('虚构公司', { start: -1, end: 2 })).toBeNull();
  });
});

describe('冲突字段的来源是 Word（#255）', () => {
  it('小标签写材料名、不写页码，切换后显示 Word 文字并标出位置', () => {
    const caseState: Pick<CaseState, 'run_id' | 'material_locations'> = {
      run_id: RUN_ID,
      material_locations: {
        install_address: {
          reason: 'conflict',
          sources: [
            {
              field: 'install_address',
              name: '虚构安装合同.docx',
              material: WORD,
              page: 1,
              reason: 'normal',
              boxes: [],
              word: { mark: { start: 3, end: 8 }, others: 1, unmarked: null },
            },
          ],
        },
      },
    };
    const view = materialPanelView({ caseState, edits: {}, selectedKey: 'install_address' });
    if (view.kind !== 'conflict') throw new Error('应为冲突视图');
    expect(view.tabs[0]).toStrictEqual({
      sourceField: 'install_address',
      label: '虚构安装合同',
      page: {
        kind: 'page',
        fieldKey: 'install_address',
        materialUrl: TEXT_URL,
        page: 1,
        word: { note: NOTE, mark: { start: 3, end: 8 } },
        notes: ['文中另有 1 处相同文字，高亮的是系统取的那一处，请核对'],
      },
    });
  });
});

describe('#256 的说明在 Word 材料上', () => {
  it('律师修改后 → 仍显示 Word 文字、标出系统原来取的位置，说明层先写「已修改为 ××」', () => {
    const caseState: Pick<CaseState, 'run_id' | 'material_locations'> = {
      run_id: RUN_ID,
      material_locations: {
        install_address: {
          material: WORD,
          page: 1,
          reason: 'normal',
          word: { mark: { start: 3, end: 8 }, others: 1, unmarked: null },
        },
      },
    };
    const view = materialPanelView({
      caseState,
      edits: { install_address: '虚构市某路2号' },
      selectedKey: 'install_address',
    });
    expect(view).toMatchObject({
      kind: 'page',
      materialUrl: TEXT_URL,
      word: { note: NOTE, mark: { start: 3, end: 8 } },
      notes: ['已修改为 虚构市某路2号', '文中另有 1 处相同文字，高亮的是系统取的那一处，请核对'],
    });
  });

  it('多份材料同等命中、其中一份是 Word → Word 的标签写材料名，切过去显示 Word 文字', () => {
    const caseState: Pick<CaseState, 'run_id' | 'material_locations'> = {
      run_id: RUN_ID,
      material_locations: {
        contract_no: {
          reason: 'same_hit',
          candidates: [
            {
              name: '虚构安装合同.docx',
              chosen: false,
              material: WORD,
              page: 1,
              boxes: [],
              hits: 0,
              no_box: null,
              word: { mark: { start: 5, end: 12 }, others: 0, unmarked: null },
            },
          ],
        },
      },
    };
    const view = materialPanelView({ caseState, edits: {}, selectedKey: 'contract_no' });
    if (view.kind !== 'same_hit') throw new Error('应为同等命中视图');
    expect(view.tabs[0]).toStrictEqual({
      label: '虚构安装合同',
      page: {
        kind: 'page',
        fieldKey: 'contract_no',
        materialUrl: `/api/case/${RUN_ID}/material/${WORD}/text`,
        page: 1,
        word: { note: NOTE, mark: { start: 5, end: 12 } },
      },
    });
  });
});
