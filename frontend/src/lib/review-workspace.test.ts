// 审核工作区视图模型（#246）：输入案件状态、律师修改、选中字段，输出材料面板显示的材料与页码。数据全部虚构
import { describe, expect, it } from 'vitest';
import {
  CHOSEN_TAG,
  DERIVED_FIELD,
  FIELD_NOT_FOUND,
  MATERIAL_CANNOT_OPEN,
  NO_BOX_NOTES,
  editedNote,
  fieldKeyAction,
  materialLoadErrorMessage,
  materialPanelView,
  missingFieldPageView,
  multipleHitsNote,
  sameHitMessage,
  selectField,
  type FieldKeyTarget,
} from './review-workspace';
import type { CaseState, NoBoxReason } from './types';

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
    const empty = { kind: 'empty', message: '暂无可查看的材料页' };
    const located = { contract_no: { material: MATERIAL, page: 2, reason: 'normal' as const } };
    // 文字版材料、冲突、派生等字段后端不给定位
    expect(
      materialPanelView({ caseState: caseWith(located), edits: {}, selectedKey: 'total_amount' }),
    ).toEqual(empty);
    // 功能开关关闭时后端定位为空；旧后端不返回该字段
    expect(
      materialPanelView({ caseState: caseWith({}), edits: {}, selectedKey: 'contract_no' }),
    ).toEqual(empty);
    expect(
      materialPanelView({ caseState: caseWith(undefined), edits: {}, selectedKey: 'contract_no' }),
    ).toEqual(empty);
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

  it('选中缺失字段 → 「系统未找到此字段」，列出每份上传材料读过 / 没读过的页；打不开的材料不给地址、标「无法在线打开」', () => {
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
      message: '系统未找到此字段',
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
      message: '模型标注的出处没有可查看的页，请在材料中自行核对',
    });
    expect(view('cannot_open')).toEqual({ kind: 'empty', message: '这份材料无法在线打开' });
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
    ).toEqual({ kind: 'empty', message: '点击左侧字段，这里显示它所在的上传材料页' });
  });
});

describe('selectField', () => {
  it('选中一个新字段 → 选中它并报一次「查看字段材料」（只带字段 key）', () => {
    expect(selectField(null, 'contract_no')).toEqual({
      selectedKey: 'contract_no',
      reportField: 'contract_no',
    });
    expect(selectField('contract_no', 'total_amount')).toEqual({
      selectedKey: 'total_amount',
      reportField: 'total_amount',
    });
  });

  it('再点已选中的字段（如点值去编辑）→ 不重复上报', () => {
    expect(selectField('contract_no', 'contract_no')).toEqual({
      selectedKey: 'contract_no',
      reportField: null,
    });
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

  it('PDF.js 解析不了（文件损坏）→ 提示核对文件后重新上传', () => {
    const broken = Object.assign(new Error('Invalid PDF structure.'), {
      name: 'InvalidPDFException',
    });
    expect(materialLoadErrorMessage(broken)).toBe(
      '上传材料加载失败：上传材料无法打开，请核对文件后重新上传',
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

  it('派生字段 → 提示「按律师确认的规则推出，请在预览页核对」，不跳页；改过的同样标注', () => {
    const caseState = caseWith({ jurisdiction_text: { reason: 'derived' } });
    expect(materialPanelView({ caseState, edits: {}, selectedKey: 'jurisdiction_text' })).toEqual({
      kind: 'empty',
      message: DERIVED_FIELD,
    });
    expect(DERIVED_FIELD).toBe('按律师确认的规则推出，请在预览页核对');
    const edited = materialPanelView({
      caseState,
      edits: { jurisdiction_text: '虚构区人民法院' },
      selectedKey: 'jurisdiction_text',
    });
    expect(edited).toEqual({ kind: 'empty', message: DERIVED_FIELD, notes: [editedNote('虚构区人民法院')] });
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
      message: sameHitMessage(2),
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
    expect(sameHitMessage(2)).toContain('另有 2 份材料同样命中');
    expect(sameHitMessage(2)).toContain('不是原文核实出来的');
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
      equivalent: '原文写法与字段值不同，未标出位置，请在本页核对',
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
  });
});
