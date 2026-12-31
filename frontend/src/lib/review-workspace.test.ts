// 审核工作区视图模型（#246）：输入案件状态、律师修改、选中字段，输出材料面板显示的材料与页码。数据全部虚构
import { describe, expect, it } from 'vitest';
import {
  CANDIDATE_SOURCES,
  CANDIDATE_TEXT_ONLY,
  CHOSEN_TAG,
  CITED_AT_EXTRACTION_TAG,
  CONFLICT_SOURCES,
  DERIVED_ANCHORED_PAGE_NOTICES,
  DERIVED_BLANK_NOTE,
  DERIVED_BLANK_PAGE_NOTICE,
  DERIVED_NOTES,
  DERIVED_PAGE_NOTICES,
  DERIVED_SAME_HIT_NOTE,
  FIELD_NOT_FOUND,
  MATERIAL_CANNOT_OPEN,
  NO_BOX_NOTES,
  NO_MATERIAL_PAGE,
  PICK_A_CANDIDATE,
  SINGLE_SOURCE,
  SOURCE_WITHOUT_PAGE,
  VALUE_NOT_ON_PAGE,
  candidateSourceView,
  editedNote,
  fieldKeyAction,
  materialLoadErrorMessage,
  materialPanelView,
  missingFieldPageView,
  multipleHitsNote,
  panelFieldLabel,
  panelFieldSource,
  panelFieldStatus,
  panelFieldValue,
  pendingInputs,
  plainOptions,
  sameHitMessage,
  jumpToField,
  selectField,
  type FieldKeyTarget,
} from './review-workspace';
import type {
  CaseState,
  ConflictLocation,
  ExtractedFields,
  NoBoxReason,
  PendingDecision,
  SameHitMaterial,
  ValidationCheck,
} from './types';

const RUN_ID = 'a'.repeat(32);
const MATERIAL = 'b'.repeat(32);

function caseWith(locations?: CaseState['material_locations']): Pick<
  CaseState,
  'run_id' | 'material_locations'
> {
  return { run_id: RUN_ID, material_locations: locations };
}

describe('materialPanelView', () => {
  it('选中扫描件里定位到的字段 → 这份上传材料的对应页', () => {
    const view = materialPanelView({
      caseState: caseWith({ contract_no: { material: MATERIAL, page: 2, reason: 'normal' } }),
      edits: {},
      selectedKey: 'contract_no',
    });
    expect(view).toEqual({
      kind: 'page',
      fieldKey: 'contract_no',
      materialUrl: `/api/case/${RUN_ID}/material/${MATERIAL}`,
      page: 2,
    });
  });

  it('选中审核页显示「待核实」的扫描件字段（OCR 识别）→ 同样跳到这份上传材料的对应页', () => {
    const view = materialPanelView({
      caseState: caseWith({
        contract_no: { material: MATERIAL, page: 3, reason: 'ocr_uncertain' },
      }),
      edits: {},
      selectedKey: 'contract_no',
    });
    expect(view).toEqual({
      kind: 'page',
      fieldKey: 'contract_no',
      materialUrl: `/api/case/${RUN_ID}/material/${MATERIAL}`,
      page: 3,
    });
  });

  it('定位带高亮框（文字页上搜得到坐标）→ 跳到这一页并原样输出全部框：跨行的、多处命中互不相连的都给', () => {
    const boxes = [
      // 第一处命中，跨两行
      { x0: 70, y0: 190, x1: 160, y1: 202 },
      { x0: 20, y0: 175, x1: 110, y1: 187 },
      // 同一页另一处命中，与上面不相连
      { x0: 120, y0: 40, x1: 200, y1: 52 },
    ];
    const view = materialPanelView({
      caseState: caseWith({
        install_address: { material: MATERIAL, page: 2, reason: 'ocr_uncertain', boxes },
      }),
      edits: {},
      selectedKey: 'install_address',
    });
    expect(view).toEqual({
      kind: 'page',
      fieldKey: 'install_address',
      materialUrl: `/api/case/${RUN_ID}/material/${MATERIAL}`,
      page: 2,
      boxes,
    });
  });

  it('定位没有框（扫描页、坐标搜不中）→ 只输出页码，不输出框', () => {
    const pageOnly = {
      kind: 'page',
      fieldKey: 'contract_no',
      materialUrl: `/api/case/${RUN_ID}/material/${MATERIAL}`,
      page: 3,
    };
    for (const boxes of [[], undefined]) {
      const view = materialPanelView({
        caseState: caseWith({ contract_no: { material: MATERIAL, page: 3, reason: 'normal', boxes } }),
        edits: {},
        selectedKey: 'contract_no',
      });
      expect(view).toStrictEqual(pageOnly);
    }
  });

  it('选中的字段没有定位 → 「暂无可查看的材料页」', () => {
    const empty = (fieldKey: string) => ({ kind: 'empty', fieldKey, message: '暂无可查看的材料页' });
    const located = { contract_no: { material: MATERIAL, page: 2, reason: 'normal' as const } };
    // 文字版材料、冲突、派生等字段后端不给定位
    expect(
      materialPanelView({ caseState: caseWith(located), edits: {}, selectedKey: 'total_amount' }),
    ).toEqual(empty('total_amount'));
    // 没有定位时后端给空对象；旧后端不返回该字段
    expect(
      materialPanelView({ caseState: caseWith({}), edits: {}, selectedKey: 'contract_no' }),
    ).toEqual(empty('contract_no'));
    expect(
      materialPanelView({ caseState: caseWith(undefined), edits: {}, selectedKey: 'contract_no' }),
    ).toEqual(empty('contract_no'));
  });

  it('选中原文未找到的待核实字段 → 跳到模型出处写的页，不画框，顶部提示这一页没找到这个值', () => {
    const view = materialPanelView({
      caseState: caseWith({
        // 后端不给原文未找到的字段框；万一给了也不画：这一页没有找到这个值，框不出任何东西
        contract_title: {
          material: MATERIAL,
          page: 4,
          reason: 'not_found',
          boxes: [{ x0: 10, y0: 10, x1: 50, y1: 20 }],
        },
      }),
      edits: {},
      selectedKey: 'contract_title',
    });
    expect(view).toStrictEqual({
      kind: 'page',
      fieldKey: 'contract_title',
      materialUrl: `/api/case/${RUN_ID}/material/${MATERIAL}`,
      page: 4,
      notice: '系统在这一页没有找到这个值，请核对',
    });
  });

  it('选中缺失字段 → 「系统没有找到这一项」，列出每份上传材料读过 / 没读过的页；打不开的材料不给地址、标「无法在线打开」', () => {
    const view = materialPanelView({
      caseState: caseWith({
        contract_title: {
          reason: 'missing',
          materials: [
            { name: '虚构审批表.pdf', material: null, read: [1], unread: [] },
            { name: '虚构安装合同.pdf', material: MATERIAL, read: [1, 2], unread: [3, 4] },
          ],
        },
      }),
      edits: {},
      selectedKey: 'contract_title',
    });
    expect(view).toStrictEqual({
      kind: 'missing',
      fieldKey: 'contract_title',
      message: '系统没有找到这一项',
      materials: [
        { name: '虚构审批表.pdf', read: [1], unread: [], tag: '无法在线打开' },
        {
          name: '虚构安装合同.pdf',
          materialUrl: `/api/case/${RUN_ID}/material/${MATERIAL}`,
          read: [1, 2],
          unread: [3, 4],
        },
      ],
    });
  });

  it('选中原文未找到、但没有可查看页的字段 → 按原因提示：出处没有可查看的页 / 材料无法在线打开', () => {
    const view = (cause: 'no_page' | 'cannot_open') =>
      materialPanelView({
        caseState: caseWith({ contract_title: { reason: 'not_found_unviewable', cause } }),
        edits: {},
        selectedKey: 'contract_title',
      });
    expect(view('no_page')).toEqual({
      kind: 'empty',
      fieldKey: 'contract_title',
      message: '系统注明的来源没有可查看的页，请在材料中自行核对',
    });
    expect(view('cannot_open')).toEqual({
      kind: 'empty',
      fieldKey: 'contract_title',
      message: '这份材料无法在线打开',
    });
  });

  it('缺失字段的读过 / 没读过页列表里点一页 → 显示这份上传材料的这一页，不画框、不提示', () => {
    const missing = materialPanelView({
      caseState: caseWith({
        contract_title: {
          reason: 'missing',
          materials: [{ name: '虚构安装合同.pdf', material: MATERIAL, read: [1], unread: [2] }],
        },
      }),
      edits: {},
      selectedKey: 'contract_title',
    });
    if (missing.kind !== 'missing') throw new Error('应为缺失视图');
    const url = missing.materials[0].materialUrl!;
    expect(missingFieldPageView(missing, url, 2)).toStrictEqual({
      kind: 'page',
      fieldKey: 'contract_title',
      materialUrl: url,
      page: 2,
    });
  });

  it('还没有选中字段 → 提示点左侧字段查看材料', () => {
    const located = { contract_no: { material: MATERIAL, page: 2, reason: 'normal' as const } };
    expect(
      materialPanelView({ caseState: caseWith(located), edits: {}, selectedKey: null }),
    ).toEqual({ kind: 'empty', message: '点击左侧任意一项，这里显示它所在的上传材料页' });
  });
});

// 冲突字段（#255）：台数审批表 6 台、合同 5 台、验收报告 6 台（审批表是文字版材料，定不到页）
const APPROVAL_SRC = '《虚构审批表.pdf》第1页';
const QTY_CONFLICT: ConflictLocation = {
  reason: 'conflict',
  sources: [
    {
      field: 'elevator_qty_by_approval',
      name: null,
      material: null,
      page: null,
      reason: null,
      boxes: [],
    },
    {
      field: 'elevator_qty_by_contract',
      name: '虚构安装合同.pdf',
      material: MATERIAL,
      page: 3,
      reason: 'normal',
      boxes: [{ x0: 20, y0: 200, x1: 80, y1: 212 }],
    },
    {
      field: 'elevator_qty_by_acceptance',
      name: '虚构验收报告.pdf',
      material: 'c'.repeat(32),
      page: 2,
      reason: 'not_found',
      boxes: [],
    },
  ],
};

const PENDING: PendingDecision = {
  kind: 'conflict',
  question: '检测到数据冲突，请核实并确定取值',
  options: [],
  field_keys: ['elevator_qty'],
  field_options: { elevator_qty: [{ value: '6', source: '审批表写 6 台' }] },
};

function conflictCase(): Parameters<typeof candidateSourceView>[0]['caseState'] {
  return {
    run_id: RUN_ID,
    pending: PENDING,
    material_locations: { elevator_qty: QTY_CONFLICT },
    extracted_fields: {
      elevator_qty_by_approval: { value: '6台', src: APPROVAL_SRC },
    } as unknown as ExtractedFields,
  };
}

const contractTab = {
  sourceField: 'elevator_qty_by_contract',
  label: '虚构安装合同 第 3 页',
  page: {
    kind: 'page',
    fieldKey: 'elevator_qty',
    materialUrl: `/api/case/${RUN_ID}/material/${MATERIAL}`,
    page: 3,
    boxes: [{ x0: 20, y0: 200, x1: 80, y1: 212 }],
  },
};
const acceptanceTab = {
  sourceField: 'elevator_qty_by_acceptance',
  label: '虚构验收报告 第 2 页',
  page: {
    kind: 'page',
    fieldKey: 'elevator_qty',
    materialUrl: `/api/case/${RUN_ID}/material/${'c'.repeat(32)}`,
    page: 2,
    notice: VALUE_NOT_ON_PAGE,
  },
};
const approvalTab = {
  sourceField: 'elevator_qty_by_approval',
  label: '台数（审批表）',
  text: `${SOURCE_WITHOUT_PAGE}${APPROVAL_SRC}`,
};

describe('materialPanelView：冲突字段（#255）', () => {
  it('多个来源 → 每个来源一个小标签：能跳页的带材料页与框，原文未找到的提示核对，定不到页的退回出处文字', () => {
    const view = materialPanelView({
      caseState: conflictCase(),
      edits: {},
      selectedKey: 'elevator_qty',
    });
    expect(view).toEqual({
      kind: 'conflict',
      fieldKey: 'elevator_qty',
      message: CONFLICT_SOURCES,
      tabs: [approvalTab, contractTab, acceptanceTab],
      active: 0,
    });
  });

  it('只有一个来源（台数的单个来源字段、出处写了不一致的字段）→ 提示换成「这个值与其他来源不一致」', () => {
    const view = materialPanelView({
      caseState: { ...conflictCase(), material_locations: {
        elevator_qty_by_contract: { reason: 'conflict', sources: [QTY_CONFLICT.sources[1]] },
      } },
      edits: {},
      selectedKey: 'elevator_qty_by_contract',
    });
    expect(view).toEqual({
      kind: 'conflict',
      fieldKey: 'elevator_qty_by_contract',
      message: SINGLE_SOURCE,
      tabs: [{ ...contractTab, page: { ...contractTab.page, fieldKey: 'elevator_qty_by_contract' } }],
      active: 0,
    });
    expect(SINGLE_SOURCE).toBe('这个值与其他来源不一致，下方是它自己的来源');
  });

  it('来源都没有值（定位里没有来源）→ 提示暂无可查看的材料页', () => {
    const view = materialPanelView({
      caseState: caseWith({ total_amount: { reason: 'conflict', sources: [] } }),
      edits: {},
      selectedKey: 'total_amount',
    });
    expect(view).toEqual({ kind: 'empty', fieldKey: 'total_amount', message: NO_MATERIAL_PAGE });
  });

  it('定不到页、案件状态里也没有这个字段 → 来源写「来源未注明」，不报错', () => {
    const view = materialPanelView({
      caseState: caseWith({ elevator_qty: QTY_CONFLICT }),
      edits: {},
      selectedKey: 'elevator_qty',
    });
    expect(view.kind === 'conflict' && view.tabs[0].text).toBe(`${SOURCE_WITHOUT_PAGE}来源未注明`);
  });
});

describe('candidateSourceView：断点选择时点候选值（#255）', () => {
  it('还没点候选值 → 提示点候选值', () => {
    expect(candidateSourceView({ caseState: conflictCase(), focus: null })).toEqual({
      kind: 'empty',
      message: PICK_A_CANDIDATE,
    });
  });

  it('断点没有带来源的候选值（台数确认断点只给几个台数）→ 暂无可查看的材料页', () => {
    const pending: PendingDecision = { ...PENDING, kind: 'confirm', options: ['6', '5'], field_options: {} };
    expect(candidateSourceView({ caseState: { ...conflictCase(), pending }, focus: null })).toEqual({
      kind: 'empty',
      message: NO_MATERIAL_PAGE,
    });
  });

  it('候选带结构化来源 → 只列这个候选的来源；两个来源同值时两个小标签', () => {
    const view = candidateSourceView({
      caseState: conflictCase(),
      focus: {
        fieldKey: 'elevator_qty',
        option: {
          value: '6',
          source: '审批表写 6 台：…；验收报告写 6 台：…',
          source_fields: ['elevator_qty_by_approval', 'elevator_qty_by_acceptance'],
        },
      },
    });
    expect(view).toEqual({
      kind: 'conflict',
      fieldKey: 'elevator_qty',
      message: CANDIDATE_SOURCES,
      tabs: [approvalTab, acceptanceTab],
      active: 0,
    });
    const five = candidateSourceView({
      caseState: conflictCase(),
      focus: {
        fieldKey: 'elevator_qty',
        option: { value: '5', source: '合同写 5 台：…', source_fields: ['elevator_qty_by_contract'] },
      },
    });
    expect(five.kind === 'conflict' && five.tabs).toEqual([contractTab]);
  });

  it.each([
    ['升级前的会话：候选没有 source_fields', undefined],
    ['升级前的会话：候选的 source_fields 为 null', null],
    ['推算值：不是从材料里读的', []],
  ])('%s → 退回显示候选的出处文字', (_name, sourceFields) => {
    const source = '合同写 5 台：《虚构安装合同.pdf》第3页';
    const view = candidateSourceView({
      caseState: conflictCase(),
      focus: { fieldKey: 'elevator_qty', option: { value: '5', source, source_fields: sourceFields } },
    });
    expect(view).toEqual({
      kind: 'conflict',
      fieldKey: 'elevator_qty',
      message: CANDIDATE_TEXT_ONLY,
      tabs: [{ sourceField: null, label: '来源说明', text: source }],
      active: 0,
    });
  });

  it('材料定位里没有这个来源（工作区数据缺这一项）→ 这个小标签显示该字段的出处文字', () => {
    const view = candidateSourceView({
      caseState: { ...conflictCase(), material_locations: {} },
      focus: {
        fieldKey: 'elevator_qty',
        option: { value: '6', source: '审批表写 6 台', source_fields: ['elevator_qty_by_approval'] },
      },
    });
    expect(view.kind === 'conflict' && view.tabs).toEqual([approvalTab]);
  });
});

describe('plainOptions：断点里不带来源的快捷候选', () => {
  const confirm: PendingDecision = {
    kind: 'confirm',
    question: '请确认起诉状写几台',
    options: ['6', '5'],
    field_keys: ['elevator_qty'],
  };

  it('升级前的台数确认断点只有 options → 照旧显示', () => {
    expect(plainOptions(confirm, 'elevator_qty')).toEqual(['6', '5']);
  });

  it('同一字段已有带来源的候选（同样的台数）→ 不再重复显示 options', () => {
    const withSources: PendingDecision = {
      ...confirm,
      field_options: {
        elevator_qty: [
          { value: '6', source: '审批表写 6 台', source_fields: ['elevator_qty_by_approval'] },
          { value: '5', source: '合同写 5 台', source_fields: ['elevator_qty_by_contract'] },
        ],
      },
    };
    expect(plainOptions(withSources, 'elevator_qty')).toEqual([]);
  });
});

describe('selectField、jumpToField', () => {
  it('选中一个新字段 → 选中它、右侧切到「材料」，并报一次「查看字段材料」（只带字段 key）', () => {
    expect(selectField(null, 'contract_no')).toEqual({
      selectedKey: 'contract_no',
      tab: 'material',
      drawerOpen: true,
      jump: null,
      reportField: 'contract_no',
    });
    expect(selectField('contract_no', 'total_amount')).toMatchObject({
      selectedKey: 'total_amount',
      reportField: 'total_amount',
    });
  });

  it('再点已选中的字段（如点值去编辑）→ 不重复上报', () => {
    expect(selectField('contract_no', 'contract_no')).toMatchObject({
      selectedKey: 'contract_no',
      reportField: null,
    });
  });

  it('从清单跳来 → 同样选中、切到「材料」，字段表滚到这一行；之后在表里点别的行，不再滚回来', () => {
    const jumped = jumpToField(null, 'contract_no');
    expect(jumped).toEqual({ ...selectField(null, 'contract_no'), jump: { key: 'contract_no' } });
    expect(selectField(jumped.selectedKey, 'total_amount').jump).toBeNull();
  });

  it('同一字段连跳两次 → 每次给新对象，照样滚；不重复上报', () => {
    const first = jumpToField(null, 'contract_no');
    const second = jumpToField(first.selectedKey, 'contract_no');
    expect(second.jump).toEqual(first.jump);
    expect(second.jump).not.toBe(first.jump);
    expect(second.reportField).toBeNull();
  });
});

describe('materialLoadErrorMessage', () => {
  const httpError = (status: number) =>
    Object.assign(new Error(`Unexpected server response (${status})`), {
      name: 'ResponseException',
      status,
    });

  it('登录过期（401）→ 提示重新登录，不说成网络问题', () => {
    expect(materialLoadErrorMessage(httpError(401))).toBe(
      '上传材料加载失败：登录已过期，请重新登录',
    );
  });

  it('材料下载接口回 404（会话过期或不是本人的材料）→ 提示会话可能已过期', () => {
    expect(materialLoadErrorMessage(httpError(404))).toBe(
      '上传材料加载失败：会话可能已过期，请刷新页面后重试',
    );
  });

  it('材料下载接口回 5xx → 提示服务器出错，请稍后重试', () => {
    expect(materialLoadErrorMessage(httpError(500))).toBe(
      '上传材料加载失败：服务器出错，请稍后重试',
    );
    expect(materialLoadErrorMessage(httpError(503))).toBe(
      '上传材料加载失败：服务器出错，请稍后重试',
    );
  });

  it('PDF.js 解析不了（文件损坏）→ 提示核对文件，写明在哪一步换一份', () => {
    const broken = Object.assign(new Error('Invalid PDF structure.'), {
      name: 'InvalidPDFException',
    });
    expect(materialLoadErrorMessage(broken)).toBe(
      '上传材料加载失败：上传材料无法打开，请核对文件；要换一份，请在「核对信息」一步点「补充材料」',
    );
  });

  it('其他 4xx → 归入其余，提示网络问题，请重试', () => {
    expect(materialLoadErrorMessage(httpError(416))).toBe('上传材料加载失败：网络问题，请重试');
  });

  it('网络中断等其他失败 → 提示网络问题，请重试', () => {
    const retry = '上传材料加载失败：网络问题，请重试';
    expect(materialLoadErrorMessage(new TypeError('Failed to fetch'))).toBe(retry);
    expect(materialLoadErrorMessage(undefined)).toBe(retry);
  });
});

describe('fieldKeyAction（键盘逐项核对，#258）', () => {
  // 审核页显示的字段按显示顺序（分组后、「只看需处理的」筛过）
  const ORDER = ['plaintiff_name', 'contract_no', 'total_amount'];
  const press = (
    selectedKey: string | null,
    key: string,
    target: FieldKeyTarget = 'other',
    order: readonly string[] = ORDER,
  ) => fieldKeyAction({ order, selectedKey, key, target });

  it('↓ 切到下一个字段，↑ 切到上一个字段', () => {
    expect(press('contract_no', 'ArrowDown')).toEqual({ kind: 'select', key: 'total_amount' });
    expect(press('contract_no', 'ArrowUp')).toEqual({ kind: 'select', key: 'plaintiff_name' });
  });

  it('焦点在行内按钮（如值、反馈）上时方向键同样切换字段', () => {
    expect(press('contract_no', 'ArrowDown', 'control')).toEqual({
      kind: 'select',
      key: 'total_amount',
    });
  });

  it('到最后一个再按 ↓、到第一个再按 ↑ → 停在原处，不绕回另一头（仍拦下方向键，表格不滚走）', () => {
    expect(press('total_amount', 'ArrowDown')).toEqual({ kind: 'stay' });
    expect(press('plaintiff_name', 'ArrowUp')).toEqual({ kind: 'stay' });
  });

  it('还没选中字段时 ↓ / ↑ 都从第一个字段开始', () => {
    for (const key of ['ArrowDown', 'ArrowUp']) {
      expect(press(null, key)).toEqual({ kind: 'select', key: 'plaintiff_name' });
    }
  });

  it('跳过审核页不显示的字段：选中的字段已不显示（如勾了「只看需处理的」）→ 从第一个显示的字段开始', () => {
    const shown = ['contract_no', 'total_amount'];
    expect(press('plaintiff_name', 'ArrowDown', 'other', shown)).toEqual({
      kind: 'select',
      key: 'contract_no',
    });
    // 不显示的字段不会被方向键选中
    expect(press('contract_no', 'ArrowUp', 'other', shown)).toEqual({ kind: 'stay' });
  });

  it('没有显示的字段 → 不动', () => {
    expect(press(null, 'ArrowDown', 'other', [])).toBeNull();
  });

  it('回车 → 编辑当前选中的字段', () => {
    expect(press('contract_no', 'Enter')).toEqual({ kind: 'edit', key: 'contract_no' });
  });

  it('回车：没选中字段、选中的字段不显示 → 不动', () => {
    expect(press(null, 'Enter')).toBeNull();
    expect(press('plaintiff_name', 'Enter', 'other', ['contract_no'])).toBeNull();
  });

  it('焦点在按钮上按回车 → 交给按钮本身（点值即编辑、点反馈即反馈），不另行处理', () => {
    expect(press('contract_no', 'Enter', 'control')).toBeNull();
  });

  it('正在编辑（焦点在输入框）时方向键与回车都不切换、不拦截', () => {
    for (const key of ['ArrowDown', 'ArrowUp', 'Enter']) {
      expect(press('contract_no', key, 'text')).toBeNull();
    }
  });

  it('其他按键 → 不处理', () => {
    expect(press('contract_no', 'ArrowLeft')).toBeNull();
  });
});

describe('pendingInputs：断点输入框的初值', () => {
  const pending: PendingDecision = {
    kind: 'conflict',
    question: '检测到数据冲突',
    options: [],
    field_keys: ['elevator_qty', 'contract_no'],
  };

  it('每个待决字段取当前抽取值；缺失的、非字符串的照样转成文字，没有值时为空串', () => {
    const fields = {
      elevator_qty: { value: 5, src: '《虚构安装合同.pdf》第2页' },
      contract_no: { value: null, src: '' },
    } as unknown as ExtractedFields;
    expect(pendingInputs(pending, fields)).toEqual({ elevator_qty: '5', contract_no: '' });
  });

  it('台数确认断点不预填抽取的台数，其他确认断点照旧（#560）', () => {
    const fields = {
      elevator_qty: { value: 10, src: '《虚构安装合同.pdf》第2页' },
      payable_ratio: { value: '95%', src: '《虚构安装合同.pdf》第3页' },
    } as unknown as ExtractedFields;
    const confirm = (key: string): PendingDecision => ({
      kind: 'confirm',
      question: '请确认',
      options: [],
      field_keys: [key],
    });
    expect(pendingInputs(confirm('elevator_qty'), fields)).toEqual({ elevator_qty: '' });
    expect(pendingInputs(confirm('payable_ratio'), fields)).toEqual({ payable_ratio: '95%' });
  });

  it('案件状态里没有这个字段 → 空串，不报错', () => {
    expect(pendingInputs(pending, {} as ExtractedFields)).toEqual({
      elevator_qty: '',
      contract_no: '',
    });
  });
});

describe('materialPanelView：律师修改后、派生字段、多份材料同等命中、画框说明（#256）', () => {
  const URL = `/api/case/${RUN_ID}/material/${MATERIAL}`;
  const BOX = { x0: 70, y0: 190, x1: 160, y1: 202 };

  it('律师修改后 → 仍显示系统原来抽取的位置、照样画框，顶部标注「已修改为 ××」', () => {
    const view = materialPanelView({
      caseState: caseWith({
        contract_no: {
          material: MATERIAL,
          page: 2,
          reason: 'normal',
          boxes: [BOX],
          hits: 1,
          no_box: null,
        },
      }),
      edits: { contract_no: 'XG-2026-0815' },
      selectedKey: 'contract_no',
    });
    expect(view).toEqual({
      kind: 'page',
      fieldKey: 'contract_no',
      materialUrl: URL,
      page: 2,
      boxes: [BOX],
      notes: [editedNote('XG-2026-0815')],
    });
    expect(editedNote('XG-2026-0815')).toBe('已修改为 XG-2026-0815');
  });

  it('律师把值清空 → 标注「已修改为空值」；只看选中字段自己的修改', () => {
    const caseState = caseWith({
      contract_no: { material: MATERIAL, page: 2, reason: 'normal' },
      contract_title: { material: MATERIAL, page: 1, reason: 'normal' },
    });
    const cleared = materialPanelView({
      caseState,
      edits: { contract_no: ' ' },
      selectedKey: 'contract_no',
    });
    expect(cleared.kind === 'page' && cleared.notes).toEqual(['已修改为空值']);
    const other = materialPanelView({
      caseState,
      edits: { contract_no: 'X' },
      selectedKey: 'contract_title',
    });
    expect(other.kind === 'page' && other.notes).toBeUndefined();
  });

  it('律师修改后、画框说明同时有 → 修改标注在前，画框说明在后；缺失字段改过也标注', () => {
    const view = materialPanelView({
      caseState: caseWith({
        install_address: {
          material: MATERIAL,
          page: 3,
          reason: 'ocr_uncertain',
          boxes: [],
          hits: 0,
          no_box: 'scanned',
        },
        contract_title: { reason: 'missing', materials: [] },
      }),
      edits: { install_address: '虚构省梧桐市长林路1号', contract_title: '虚构安装合同' },
      selectedKey: 'install_address',
    });
    expect(view.kind === 'page' && view.notes).toEqual([
      editedNote('虚构省梧桐市长林路1号'),
      NO_BOX_NOTES.scanned,
    ]);
    const missing = materialPanelView({
      caseState: caseWith({ contract_title: { reason: 'missing', materials: [] } }),
      edits: { contract_title: '虚构安装合同' },
      selectedKey: 'contract_title',
    });
    expect(missing).toEqual({
      kind: 'missing',
      fieldKey: 'contract_title',
      message: FIELD_NOT_FOUND,
      materials: [],
      notes: [editedNote('虚构安装合同')],
    });
  });

  it('派生字段 → 按来源提示、不跳页：按规则推出 / 原告信息表 / 律师给定的固定值；改过的同样标注', () => {
    const view = (key: string, source: 'rule' | 'plaintiff_table' | 'lawyer_fixed') =>
      materialPanelView({
        caseState: caseWith({ [key]: { reason: 'derived', source } }),
        edits: {},
        selectedKey: key,
      });
    expect(view('jurisdiction_text', 'rule')).toEqual({
      kind: 'empty',
      fieldKey: 'jurisdiction_text',
      message: DERIVED_NOTES.rule,
    });
    expect(view('plaintiff_credit_code', 'plaintiff_table')).toEqual({
      kind: 'empty',
      fieldKey: 'plaintiff_credit_code',
      message: DERIVED_NOTES.plaintiff_table,
    });
    expect(view('plaintiff_phone', 'lawyer_fixed')).toEqual({
      kind: 'empty',
      fieldKey: 'plaintiff_phone',
      message: DERIVED_NOTES.lawyer_fixed,
    });
    expect(DERIVED_NOTES).toEqual({
      rule: '按律师确认的规则推出，请在预览页核对',
      plaintiff_table: '这一项取自原告信息表，不在案件材料里，请在预览页核对',
      lawyer_fixed: '这一项是律师给定的固定号码，不在案件材料里，请在预览页核对',
    });
    const edited = materialPanelView({
      caseState: caseWith({ jurisdiction_text: { reason: 'derived', source: 'rule' } }),
      edits: { jurisdiction_text: '虚构区人民法院' },
      selectedKey: 'jurisdiction_text',
    });
    expect(edited).toEqual({
      kind: 'empty',
      fieldKey: 'jurisdiction_text',
      message: DERIVED_NOTES.rule,
      notes: [editedNote('虚构区人民法院')],
    });
  });

  describe('派生字段没有出处页，系统没有填值（#581）', () => {
    type Source = 'rule' | 'plaintiff_table' | 'lawyer_fixed';
    const message = (
      key: string,
      value: string | null,
      { source = 'rule', edits = {} }: { source?: Source; edits?: Record<string, string> } = {},
    ) => {
      const view = materialPanelView({
        caseState: {
          ...caseWith({ [key]: { reason: 'derived', source } }),
          extracted_fields: { [key]: { value, src: '虚构来源' } } as unknown as ExtractedFields,
        },
        edits,
        selectedKey: key,
      });
      return view.kind === 'empty' ? view.message : view.kind;
    };

    it.each<[string, string, string | null, Source]>([
      ['推不出的', 'claim_amount', null, 'rule'],
      ['空白串', 'claim_amount', '  ', 'rule'],
      ['原告信息表里查不到的', 'plaintiff_credit_code', null, 'plaintiff_table'],
      ['固定号码是空的', 'plaintiff_phone', null, 'lawyer_fixed'],
      ['按规则不写的：已付款比例', 'paid_note', '', 'rule'],
      ['按规则不写的：补充协议表述', 'supplement_sentence', '', 'rule'],
    ])('%s → 只说没有填写、原因看来源；律师填了也一样', (_, key, value, source) => {
      expect(message(key, value, { source })).toBe('系统没有填写这一项，原因见上方来源');
      expect(message(key, value, { source, edits: { [key]: '虚构内容' } })).toBe(DERIVED_BLANK_NOTE);
    });

    it('系统填了值 → 提示不变，律师改掉或清空也一样', () => {
      for (const source of ['rule', 'plaintiff_table', 'lawyer_fixed'] as const) {
        expect(message('claim_amount', '40000', { source })).toBe(DERIVED_NOTES[source]);
        for (const edited of ['50000', '']) {
          expect(message('claim_amount', '40000', { source, edits: { claim_amount: edited } })).toBe(
            DERIVED_NOTES[source],
          );
        }
      }
    });
  });

  it('旧后端的派生定位没有 source → 按规则推出的提示', () => {
    const view = materialPanelView({
      caseState: caseWith({ jurisdiction_text: { reason: 'derived' } }),
      edits: {},
      selectedKey: 'jurisdiction_text',
    });
    expect(view).toEqual({
      kind: 'empty',
      fieldKey: 'jurisdiction_text',
      message: DERIVED_NOTES.rule,
    });
  });

  it('派生字段带出处页（被告名称等「以合同为准」）→ 跳到这一页、不画框，醒目提示值是推出来的，按来源分文案', () => {
    const view = (source?: 'rule' | 'plaintiff_table' | 'lawyer_fixed') =>
      materialPanelView({
        caseState: caseWith({
          defendant_name: { reason: 'derived', source, material: MATERIAL, page: 3 },
        }),
        edits: {},
        selectedKey: 'defendant_name',
      });
    const page = (notice: string) => ({
      kind: 'page',
      fieldKey: 'defendant_name',
      materialUrl: `/api/case/${RUN_ID}/material/${MATERIAL}`,
      page: 3,
      notice,
    });
    expect(view('rule')).toEqual(page(DERIVED_PAGE_NOTICES.rule));
    expect(view('plaintiff_table')).toEqual(page(DERIVED_PAGE_NOTICES.plaintiff_table));
    expect(view('lawyer_fixed')).toEqual(page(DERIVED_PAGE_NOTICES.lawyer_fixed));
    // 旧后端没有 source：按规则推出
    expect(view()).toEqual(page(DERIVED_PAGE_NOTICES.rule));
    expect(DERIVED_PAGE_NOTICES).toEqual({
      rule: '这一项按律师确认的规则推出，不是原样摘录；下方是它依据的材料页，写法可能不同，请对照核对',
      plaintiff_table:
        '这一项取自原告信息表，不是原样摘录；下方是来源注明的材料页，写法可能不同，请对照核对',
      lawyer_fixed:
        '这一项是律师给定的固定号码，不是原样摘录；下方是来源注明的材料页，写法可能不同，请对照核对',
    });
  });

  it('派生字段的出处没写页码、按锚定页跳过去（page_from_anchor）→ 提示出处没写页码、请对照核对，按来源分文案', () => {
    const view = (
      source: 'rule' | 'plaintiff_table' | 'lawyer_fixed',
      value: string | null = '虚构梧桐置业有限公司',
    ) =>
      materialPanelView({
        caseState: {
          ...caseWith({
            defendant_name: {
              reason: 'derived',
              source,
              material: MATERIAL,
              page: 1,
              page_from_anchor: true,
            },
          }),
          extracted_fields: {
            defendant_name: {
              value,
              src: '《虚构安装合同.pdf》；按律师规则：以合同盖章页甲方 / 买方名称为准',
            },
          } as unknown as ExtractedFields,
        },
        edits: {},
        selectedKey: 'defendant_name',
      });
    const page = (notice: string) => ({
      kind: 'page',
      fieldKey: 'defendant_name',
      materialUrl: `/api/case/${RUN_ID}/material/${MATERIAL}`,
      page: 1,
      notice,
    });
    expect(view('rule')).toEqual(page(DERIVED_ANCHORED_PAGE_NOTICES.rule));
    expect(view('plaintiff_table')).toEqual(page(DERIVED_ANCHORED_PAGE_NOTICES.plaintiff_table));
    expect(view('lawyer_fixed')).toEqual(page(DERIVED_ANCHORED_PAGE_NOTICES.lawyer_fixed));
    // 值是空的：这一页上没有可核对的值，照旧请律师对照原文填写
    expect(view('rule', null)).toEqual(page(DERIVED_BLANK_PAGE_NOTICE));
    // 跳到的可能是名称所在页，也可能是违约条款所在页（见下一条），文案不说成「该值」出现的页；
    // 仍说「不是原样摘录」，免得律师在这一页找这个值（如计算标准「一年期LPR…」不在条款页上）
    expect(DERIVED_ANCHORED_PAGE_NOTICES).toEqual({
      rule:
        '这一项按律师确认的规则推出，不是原样摘录；来源没写页码，下方是系统在材料中找到的相关原文所在页，请对照核对',
      plaintiff_table:
        '这一项取自原告信息表，不是原样摘录；来源没写页码，下方是系统在材料中找到的相关原文所在页，请对照核对',
      lawyer_fixed:
        '这一项是律师给定的固定号码，不是原样摘录；来源没写页码，下方是系统在材料中找到的相关原文所在页，请对照核对',
    });
    for (const notice of Object.values(DERIVED_ANCHORED_PAGE_NOTICES)) {
      expect(notice).toContain('不是原样摘录');
    }
  });

  it('违约条款推出的派生字段（逾期利息计算标准）出处没写页码、按条款锚定页跳 → 同一句提示', () => {
    // 后端 interest_basis_field 沿用 breach_clause_text 的出处：条款出处只写「第十二条」不写页码时，
    // 跳到的是条款原文在材料中找到的页，不是计算标准这个值出现的页
    const view = materialPanelView({
      caseState: {
        ...caseWith({
          interest_rate_basis: {
            reason: 'derived',
            source: 'rule',
            material: MATERIAL,
            page: 6,
            page_from_anchor: true,
          },
        }),
        extracted_fields: {
          interest_rate_basis: {
            value: '以未付款项为基数，按全国银行间同业拆借中心公布的一年期贷款市场报价利率计算',
            src: '《虚构安装合同.pdf》；常规话术（合同甲方逾期付款条款未写具体计付标准，按一年期 LPR，待核实）',
          },
        } as unknown as ExtractedFields,
      },
      edits: {},
      selectedKey: 'interest_rate_basis',
    });
    expect(view).toEqual({
      kind: 'page',
      fieldKey: 'interest_rate_basis',
      materialUrl: `/api/case/${RUN_ID}/material/${MATERIAL}`,
      page: 6,
      notice: DERIVED_ANCHORED_PAGE_NOTICES.rule,
    });
    expect(view.kind === 'page' && view.notice).not.toContain('该值');
  });

  it('派生字段带出处页、值却是空的（违约金计付标准认不出周期，出处带违约条款页）→ 照样跳页，提示没能推出、请对照原文填写', () => {
    const view = (value: string | null, key = 'interest_rate_basis') =>
      materialPanelView({
        caseState: {
          ...caseWith({ [key]: { reason: 'derived', source: 'rule', material: MATERIAL, page: 4 } }),
          extracted_fields: {
            [key]: { value, src: '《虚构安装合同.pdf》第4页；合同违约条款写有可能是按期计算的字样' },
          } as unknown as ExtractedFields,
        },
        edits: {},
        selectedKey: key,
      });
    const page = (notice: string, key = 'interest_rate_basis') => ({
      kind: 'page',
      fieldKey: key,
      materialUrl: `/api/case/${RUN_ID}/material/${MATERIAL}`,
      page: 4,
      notice,
    });
    expect(view(null)).toEqual(page(DERIVED_BLANK_PAGE_NOTICE));
    expect(view('  ')).toEqual(page(DERIVED_BLANK_PAGE_NOTICE)); // 空白串同空
    expect(view('一年期 LPR')).toEqual(page(DERIVED_PAGE_NOTICES.rule));
    // 可选句字段为空串是规则判定「不写这句」，不是没能推出（口径同审核页的缺失）
    expect(view('', 'breach_clause_sentence')).toEqual(
      page(DERIVED_PAGE_NOTICES.rule, 'breach_clause_sentence'),
    );
    expect(DERIVED_BLANK_PAGE_NOTICE).toBe(
      '这一项按律师确认的规则没能推出；下方是相关的材料页，请对照原文填写',
    );
  });

  it('派生字段带出处页且律师改过 → 「已修改为 ××」叠在说明里，派生提示照旧', () => {
    const view = materialPanelView({
      caseState: caseWith({
        defendant_name: { reason: 'derived', source: 'rule', material: MATERIAL, page: 3 },
      }),
      edits: { defendant_name: '虚构梧桐安装工程有限公司' },
      selectedKey: 'defendant_name',
    });
    expect(view).toEqual({
      kind: 'page',
      fieldKey: 'defendant_name',
      materialUrl: `/api/case/${RUN_ID}/material/${MATERIAL}`,
      page: 3,
      notice: DERIVED_PAGE_NOTICES.rule,
      notes: [editedNote('虚构梧桐安装工程有限公司')],
    });
  });

  it('派生字段只有 material 没有 page → 不跳页，照旧提示在预览页核对', () => {
    const view = materialPanelView({
      caseState: caseWith({ defendant_name: { reason: 'derived', material: MATERIAL } }),
      edits: {},
      selectedKey: 'defendant_name',
    });
    expect(view).toEqual({
      kind: 'empty',
      fieldKey: 'defendant_name',
      message: DERIVED_NOTES.rule,
    });
  });

  it('多份材料同等命中 → 说明另有 N 份同样命中、来源选择不是原文核实的；按候选材料分小标签，第一份是系统所选', () => {
    const other = 'c'.repeat(32);
    const view = materialPanelView({
      caseState: caseWith({
        contract_no: {
          reason: 'same_hit',
          candidates: [
            {
              name: '虚构乙方安装合同.pdf',
              chosen: true,
              material: MATERIAL,
              page: 2,
              boxes: [BOX],
              hits: 1,
              no_box: null,
            },
            {
              name: '虚构甲方安装合同.pdf',
              chosen: false,
              material: other,
              page: 5,
              boxes: [],
              hits: 0,
              no_box: 'equivalent',
            },
            {
              name: '虚构补充协议.docx',
              chosen: false,
              material: null,
              page: null,
              boxes: [],
              hits: 0,
              no_box: null,
            },
          ],
        },
      }),
      edits: {},
      selectedKey: 'contract_no',
    });
    expect(view).toEqual({
      kind: 'same_hit',
      fieldKey: 'contract_no',
      message: sameHitMessage(2, 'system'),
      tabs: [
        {
          label: `虚构乙方安装合同 第 2 页${CHOSEN_TAG}`,
          page: { kind: 'page', fieldKey: 'contract_no', materialUrl: URL, page: 2, boxes: [BOX] },
        },
        {
          label: '虚构甲方安装合同 第 5 页',
          page: {
            kind: 'page',
            fieldKey: 'contract_no',
            materialUrl: `/api/case/${RUN_ID}/material/${other}`,
            page: 5,
            notes: [NO_BOX_NOTES.equivalent],
          },
        },
        { label: '虚构补充协议', text: MATERIAL_CANNOT_OPEN },
      ],
    });
    expect(sameHitMessage(2, 'system')).toContain('另有 2 份材料同样命中');
    expect(sameHitMessage(2, 'system')).toContain('系统所选的来源不是原文核实出来的');
  });

  it('画框说明：同页多处（已全部框出）、写法不同、没找到坐标、扫描页各一句；旧后端不给分类时没有说明', () => {
    const notesOf = (loc: Partial<{ hits: number; no_box: NoBoxReason | null }>) => {
      const view = materialPanelView({
        caseState: caseWith({
          k: { material: MATERIAL, page: 2, reason: 'normal', boxes: [BOX], ...loc },
        }),
        edits: {},
        selectedKey: 'k',
      });
      return view.kind === 'page' ? view.notes : 'not a page';
    };
    expect(notesOf({ hits: 3, no_box: null })).toEqual([multipleHitsNote(3)]);
    expect(multipleHitsNote(3)).toBe('本页有 3 处相同文字，已全部框出，请核对系统取的是哪一处');
    expect(notesOf({ hits: 1, no_box: null })).toBeUndefined();
    expect(notesOf({ hits: 0, no_box: 'equivalent' })).toEqual([NO_BOX_NOTES.equivalent]);
    expect(notesOf({ hits: 0, no_box: 'no_coords' })).toEqual([NO_BOX_NOTES.no_coords]);
    expect(notesOf({ hits: 0, no_box: 'scanned' })).toEqual([NO_BOX_NOTES.scanned]);
    expect(notesOf({})).toBeUndefined();
    expect(NO_BOX_NOTES).toEqual({
      equivalent: '原文写法与左侧内容不同，未标出位置，请在本页核对',
      no_coords: '未能在本页标出位置，请在本页核对',
      scanned: '扫描页暂不标出位置，请在本页核对',
    });
  });
});

describe('materialPanelView：多份同等命中的「系统所选」只看后端给的 chosen（#256 自评）', () => {
  it('出处里认不出是哪一份（没有 chosen）→ 不给任何一份标「系统所选」，排第一的只是上传顺序', () => {
    const cand = (name: string) => ({
      name,
      chosen: false,
      material: MATERIAL,
      page: 1,
      boxes: [],
      hits: 1,
      no_box: null,
    });
    const view = materialPanelView({
      caseState: caseWith({
        contract_no: { reason: 'same_hit', candidates: [cand('虚构甲.pdf'), cand('虚构乙.pdf')] },
      }),
      edits: {},
      selectedKey: 'contract_no',
    });
    expect(view.kind === 'same_hit' && view.tabs.map((t) => t.label)).toEqual([
      '虚构甲 第 1 页',
      '虚构乙 第 1 页',
    ]);
    // 顶部说明不再提「系统所选」：没有一份标着，律师找不到它指哪一份（#397 评审）
    expect(view.kind === 'same_hit' && view.message).toBe(
      '另有 1 份材料同样命中这个值，可切换查看；系统没能确定取自哪一份，请逐份核对',
    );
  });

  it('标 chosen 的那份不是出处现在写的那份（cited_at_extraction）→ 标「最初所写」，顶部说明讲清出处与它各指哪份', () => {
    // PR #434 维护者决定：补读后模型写的那份才命中、出处没改回，审核页出处写的是另一份，不能再叫它「系统所选」
    const cand = (name: string, page: number, extra: Partial<SameHitMaterial> = {}) => ({
      name,
      chosen: false,
      material: MATERIAL,
      page,
      boxes: [],
      hits: 1,
      no_box: null,
      ...extra,
    });
    const view = materialPanelView({
      caseState: caseWith({
        contract_party_a: {
          reason: 'same_hit',
          candidates: [
            cand('虚构买卖合同.pdf', 3, { chosen: true, cited_at_extraction: true }),
            cand('虚构安装合同.pdf', 1),
          ],
        },
      }),
      edits: {},
      selectedKey: 'contract_party_a',
    });
    expect(view.kind === 'same_hit' && view.tabs.map((t) => t.label)).toEqual([
      `虚构买卖合同 第 3 页${CITED_AT_EXTRACTION_TAG}`,
      '虚构安装合同 第 1 页',
    ]);
    expect(CITED_AT_EXTRACTION_TAG).toBe('（最初所写）');
    expect(view.kind === 'same_hit' && view.message).toBe(sameHitMessage(1, 'extraction'));
    expect(sameHitMessage(1, 'extraction')).not.toContain('系统所选');
    expect(sameHitMessage(1, 'extraction')).toContain('左侧「来源」一栏写的是系统另挑的一份');
    expect(sameHitMessage(1, 'extraction')).toContain('标「最初所写」的是来源最初写的那份');
  });
});

describe('materialPanelView：派生字段沿用的上游字段同等命中（#354）', () => {
  const cand = (name: string, page: number) => ({
    name,
    chosen: false,
    material: MATERIAL,
    page,
    boxes: [],
    hits: 1,
    no_box: null,
  });
  const loc = {
    reason: 'same_hit' as const,
    candidates: [cand('虚构买卖合同.pdf', 1), cand('虚构安装合同.pdf', 3)],
    source: 'rule' as const,
  };

  it('后端给 same_hit 带 source → 按上游候选分小标签，不跳到某一份；上方注明值是按规则推出的', () => {
    const view = materialPanelView({
      caseState: caseWith({ defendant_name: loc }),
      edits: {},
      selectedKey: 'defendant_name',
    });
    expect(view.kind).toBe('same_hit');
    if (view.kind !== 'same_hit') return;
    expect(view.message).toBe(sameHitMessage(1, 'none'));
    expect(view.tabs.map((t) => t.label)).toEqual(['虚构买卖合同 第 1 页', '虚构安装合同 第 3 页']);
    expect(view.notes).toEqual([DERIVED_SAME_HIT_NOTE]);
  });

  it('律师改过派生字段 → 「已修改为 ××」排在推出说明前面', () => {
    const view = materialPanelView({
      caseState: caseWith({ defendant_name: loc }),
      edits: { defendant_name: '虚构律师改过公司' },
      selectedKey: 'defendant_name',
    });
    expect(view.notes).toEqual([editedNote('虚构律师改过公司'), DERIVED_SAME_HIT_NOTE]);
  });

  it('派生值是空的 → 换成请律师对照原文填写', () => {
    const caseState = caseWith({ defendant_name: loc });
    const view = materialPanelView({
      caseState: {
        ...caseState,
        extracted_fields: {
          defendant_name: { value: null, src: '《虚构买卖合同.pdf》；虚构出处' },
        } as unknown as ExtractedFields,
      },
      edits: {},
      selectedKey: 'defendant_name',
    });
    expect(view.notes).toEqual([DERIVED_BLANK_PAGE_NOTICE]);
  });

  it('上游字段自己（不带 source）→ 不加推出说明', () => {
    const view = materialPanelView({
      caseState: caseWith({ contract_party_a: { reason: 'same_hit', candidates: loc.candidates } }),
      edits: {},
      selectedKey: 'contract_party_a',
    });
    expect(view.kind === 'same_hit' && view.notes).toBeUndefined();
  });
});

describe('materialPanelView：冲突字段律师改过同样标注（#256 × #255）', () => {
  it('冲突字段改过 → 来源小标签不变，顶部加「已修改为 ××」', () => {
    const view = materialPanelView({
      caseState: caseWith({
        elevator_qty: {
          reason: 'conflict',
          sources: [
            { field: 'elevator_qty_by_contract', name: null, material: null, page: null, reason: null },
          ],
        },
      }),
      edits: { elevator_qty: '3' },
      selectedKey: 'elevator_qty',
    });
    expect(view.kind).toBe('conflict');
    expect(view.kind === 'conflict' && view.notes).toEqual([editedNote('3')]);
  });
});

describe('panelFieldLabel：材料面板顶部注明正在看哪个字段', () => {
  it('有选中字段的各种视图 → 用字段表同一个中文名；没有中文名的退回 key', () => {
    const page = {
      kind: 'page' as const,
      fieldKey: 'contract_sign_date',
      materialUrl: '/x',
      page: 12,
    };
    expect(panelFieldLabel(page)).toBe('签约日期');
    const missing = {
      kind: 'missing' as const,
      fieldKey: 'defendant_address',
      message: FIELD_NOT_FOUND,
      materials: [],
    };
    expect(panelFieldLabel(missing)).toBe('被告住址');
    const conflict = {
      kind: 'conflict' as const,
      fieldKey: 'elevator_qty',
      message: '',
      tabs: [],
      active: 0,
    };
    expect(panelFieldLabel(conflict)).toBe('台数（验收，写入起诉状）');
    const sameHit = { kind: 'same_hit' as const, fieldKey: 'contract_no', message: '', tabs: [] };
    expect(panelFieldLabel(sameHit)).toBe('合同编号');
    expect(panelFieldLabel({ ...page, fieldKey: 'not_a_field' })).toBe('not_a_field');
  });

  it('选中了字段、但只显示提示（派生字段没有出处页等）→ 同样注明', () => {
    // 原告信用代码取自原告信息表、不跳页：面板只有一句提示，律师也要知道这是哪个字段的
    const view = materialPanelView({
      caseState: caseWith({
        plaintiff_credit_code: { reason: 'derived', source: 'plaintiff_table' },
      }),
      edits: {},
      selectedKey: 'plaintiff_credit_code',
    });
    expect(view.kind).toBe('empty');
    expect(panelFieldLabel(view)).toBe('原告统一社会信用代码');
  });

  it('还没有选中字段 → 不注明', () => {
    const view = materialPanelView({ caseState: caseWith({}), edits: {}, selectedKey: null });
    expect(panelFieldLabel(view)).toBeNull();
    const noCandidate = candidateSourceView({ caseState: conflictCase(), focus: null });
    expect(panelFieldLabel(noCandidate)).toBeNull();
  });
});

describe('panelFieldValue：材料面板标题条上的字段值与左侧字段表这一行相同', () => {
  const fields = {
    defendant_name: { value: '虚构梧桐电梯安装有限公司', src: '《合同.pdf》第1页' },
    elevator_qty: { value: 12, src: '《合同.pdf》第3页' },
    defendant_address: { value: null, src: '' },
    penalty_cap: { value: '以未付款总额的 30% 为限', src: '《合同.pdf》第5页' },
    paid_note: { value: '', src: '合同未约定付款比例' },
    contacts: [
      { name: { value: '张三', src: '' }, phone: { value: null, src: '' } },
      { name: { value: null, src: '' }, phone: { value: null, src: '' } },
    ],
  } as unknown as ExtractedFields;
  const valueOf = (selectedKey: string | null, edits: Record<string, string> = {}) =>
    panelFieldValue({ caseState: { ...caseWith({}), extracted_fields: fields }, edits, selectedKey });

  it('抽取值原样显示，数字转成文字；联系人按字段表的拼法', () => {
    expect(valueOf('defendant_name')).toBe('虚构梧桐电梯安装有限公司');
    expect(valueOf('elevator_qty')).toBe('12');
    expect(valueOf('contacts')).toBe('张三（？）');
  });

  it('律师改过的原样显示改后的值（含空串、纯空格），与字段表这一行一致', () => {
    expect(valueOf('defendant_name', { defendant_name: '虚构梧桐电梯有限公司' })).toBe(
      '虚构梧桐电梯有限公司',
    );
    expect(valueOf('defendant_name', { defendant_name: '  ' })).toBe('  ');
    expect(valueOf('contacts', { contacts: '李四（13800000000）' })).toBe('李四（13800000000）');
  });

  it('可选句字段清空（起诉状不写这句）显示空白，不写「待补充」', () => {
    expect(valueOf('penalty_cap', { penalty_cap: '' })).toBe('');
    expect(valueOf('paid_note')).toBe('');
  });

  it('没选中字段、抽取值为 null、字段表里没有这一行、没有抽取结果 → null', () => {
    expect(valueOf(null)).toBeNull();
    expect(valueOf('defendant_address')).toBeNull();
    expect(valueOf('not_a_field')).toBeNull();
    expect(
      panelFieldValue({ caseState: caseWith({}), edits: {}, selectedKey: 'defendant_name' }),
    ).toBeNull();
  });
});

describe('panelFieldSource：标题条上的来源说明与左侧「来源」一栏同一份，写全文', () => {
  const LONG =
    '《虚构合同.pdf》第5页 第八条；合同另约定了违约金（「逾期每日按 0.5‰ 计」），系统未写入诉请，请律师决定是否主张，待核实';
  const fields = {
    contract_no: { value: 'HT-虚构-2024-001', src: '《虚构合同.pdf》第1页' },
    interest_rate_basis: { value: '一年期LPR', src: LONG },
    defendant_address: { value: null, src: '工商登记材料没有上传' },
    project_site: { value: '虚构市梧桐路 1 号', src: '  ' },
    contacts: [{ name: { value: '张三', src: '《虚构审批表.pdf》' }, phone: { value: null, src: '' } }],
  } as unknown as ExtractedFields;
  const caseState = { ...caseWith({}), extracted_fields: fields };
  const sourceOf = (selectedKey: string | null, edits: Record<string, string> = {}) =>
    panelFieldSource({ caseState, edits, selectedKey });

  it('待核实、缺失、正常的字段都写全文，不截断', () => {
    expect(sourceOf('interest_rate_basis')).toBe(LONG);
    expect(sourceOf('defendant_address')).toBe('工商登记材料没有上传');
    expect(sourceOf('contract_no')).toBe('《虚构合同.pdf》第1页');
  });

  it('律师改过的字段仍写原来的来源，与左侧这一行一致', () => {
    expect(sourceOf('interest_rate_basis', { interest_rate_basis: '五年期LPR' })).toBe(LONG);
  });

  it('左侧「来源」一栏是空的（没写来源、联系人）→ 不显示', () => {
    expect(sourceOf('project_site')).toBeNull();
    expect(sourceOf('contacts')).toBeNull();
  });

  it('没选中字段、字段表里没有这一行、没有抽取结果 → 不显示', () => {
    expect(sourceOf(null)).toBeNull();
    expect(sourceOf('not_a_field')).toBeNull();
    expect(
      panelFieldSource({ caseState: caseWith({}), edits: {}, selectedKey: 'contract_no' }),
    ).toBeNull();
  });
});

describe('panelFieldStatus：标题条的状态小标与左侧字段表这一行的状态相同，正常不出标', () => {
  const fields = {
    contract_no: { value: 'HT-虚构-2024-001', src: '《合同.pdf》第1页' },
    defendant_name: { value: '虚构梧桐电梯安装有限公司', src: '验收报告第2页（OCR识别，请核实）' },
    defendant_address: { value: null, src: '' },
    elevator_qty: { value: 12, src: '《验收报告（扫描件）.pdf》第3页' },
    penalty_cap: { value: '以未付款总额的 30% 为限', src: '《合同.pdf》第5页' },
  } as unknown as ExtractedFields;
  const qtyConflict: ValidationCheck = {
    key: 'qty_consistency',
    passed: false,
    applicable: true,
    is_conflict: true,
    message: '合同 12 台，验收报告 10 台',
    related_fields: ['elevator_qty_contract', 'elevator_qty_vge'],
  };
  const statusOf = (
    selectedKey: string | null,
    edits: Record<string, string> = {},
    validations: ValidationCheck[] = [],
  ) =>
    panelFieldStatus({
      caseState: { ...caseWith({}), extracted_fields: fields },
      edits,
      selectedKey,
      validations,
    });

  it('正常值不出标；出处《文件名》里的「扫描件」不算待核实（与字段表同口径）', () => {
    expect(statusOf('contract_no')).toBeNull();
    expect(statusOf('elevator_qty')).toBeNull();
  });

  it('出处标了 OCR 识别 → 待核实；值为 null → 缺失', () => {
    expect(statusOf('defendant_name')).toBe('ocr_uncertain');
    expect(statusOf('defendant_address')).toBe('missing');
  });

  it('当前校验结论里台数三源不一致 → 台数一行标冲突，优先于其他状态', () => {
    expect(statusOf('elevator_qty', {}, [qtyConflict])).toBe('conflict');
    expect(statusOf('contract_no', {}, [{ ...qtyConflict, related_fields: ['contract_no'] }])).toBe(
      'conflict',
    );
    expect(statusOf('elevator_qty', {}, [{ ...qtyConflict, is_conflict: false }])).toBeNull();
  });

  it('律师改过后按改后的值重算：待核实改正后不出标，补填缺失不出标，改成空白标缺失', () => {
    expect(statusOf('defendant_name', { defendant_name: '虚构梧桐电梯有限公司' })).toBeNull();
    expect(statusOf('defendant_address', { defendant_address: '虚构市梧桐路 1 号' })).toBeNull();
    expect(statusOf('contract_no', { contract_no: '  ' })).toBe('missing');
    // 改过之后重算的校验仍判冲突，照样标冲突
    expect(statusOf('elevator_qty', { elevator_qty: '11' }, [qtyConflict])).toBe('conflict');
  });

  it('可选句字段律师清空（起诉状不写这句）：字段表显示正常，标题条也不出缺失标', () => {
    expect(statusOf('penalty_cap', { penalty_cap: '' })).toBeNull();
  });

  it('没选中字段、字段表里没有这一行、没有抽取结果 → 不出标', () => {
    expect(statusOf(null)).toBeNull();
    expect(statusOf('not_a_field')).toBeNull();
    expect(
      panelFieldStatus({
        caseState: caseWith({}),
        edits: {},
        selectedKey: 'defendant_name',
        validations: [],
      }),
    ).toBeNull();
  });
});
