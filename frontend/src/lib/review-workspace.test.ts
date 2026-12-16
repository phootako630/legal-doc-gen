// 审核工作区视图模型（#246）：输入案件状态、律师修改、选中字段，输出材料面板显示的材料与页码。数据全部虚构
import { describe, expect, it } from 'vitest';
import {
  fieldKeyAction,
  materialLoadErrorMessage,
  materialPanelView,
  selectField,
} from './review-workspace';
import type { CaseState } from './types';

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
    // 文字版材料、缺失等字段后端不给定位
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

  it('↓ 切到下一个字段，↑ 切到上一个字段', () => {
    expect(
      fieldKeyAction({ order: ORDER, selectedKey: 'contract_no', key: 'ArrowDown', target: 'other' }),
    ).toEqual({ kind: 'select', key: 'total_amount' });
    expect(
      fieldKeyAction({ order: ORDER, selectedKey: 'contract_no', key: 'ArrowUp', target: 'other' }),
    ).toEqual({ kind: 'select', key: 'plaintiff_name' });
  });

  it('焦点在行内按钮（如值、反馈）上时方向键同样切换字段', () => {
    expect(
      fieldKeyAction({ order: ORDER, selectedKey: 'contract_no', key: 'ArrowDown', target: 'control' }),
    ).toEqual({ kind: 'select', key: 'total_amount' });
  });

  it('到最后一个再按 ↓、到第一个再按 ↑ → 停在原处，不绕回另一头', () => {
    expect(
      fieldKeyAction({ order: ORDER, selectedKey: 'total_amount', key: 'ArrowDown', target: 'other' }),
    ).toBeNull();
    expect(
      fieldKeyAction({ order: ORDER, selectedKey: 'plaintiff_name', key: 'ArrowUp', target: 'other' }),
    ).toBeNull();
  });

  it('还没选中字段时 ↓ / ↑ 都从第一个字段开始', () => {
    for (const key of ['ArrowDown', 'ArrowUp'] as const) {
      expect(fieldKeyAction({ order: ORDER, selectedKey: null, key, target: 'other' })).toEqual({
        kind: 'select',
        key: 'plaintiff_name',
      });
    }
  });

  it('跳过审核页不显示的字段：选中的字段已不在列表里（如勾了「只看需处理的」）→ 从第一个显示的字段开始', () => {
    const shown = ['contract_no', 'total_amount'];
    expect(
      fieldKeyAction({ order: shown, selectedKey: 'plaintiff_name', key: 'ArrowDown', target: 'other' }),
    ).toEqual({ kind: 'select', key: 'contract_no' });
    // 不显示的字段不会被方向键选中
    const next = fieldKeyAction({
      order: shown,
      selectedKey: 'contract_no',
      key: 'ArrowUp',
      target: 'other',
    });
    expect(next).toBeNull();
  });

  it('没有显示的字段 → 不动', () => {
    expect(
      fieldKeyAction({ order: [], selectedKey: null, key: 'ArrowDown', target: 'other' }),
    ).toBeNull();
  });

  it('回车 → 编辑当前选中的字段', () => {
    expect(
      fieldKeyAction({ order: ORDER, selectedKey: 'contract_no', key: 'Enter', target: 'other' }),
    ).toEqual({ kind: 'edit', key: 'contract_no' });
  });

  it('回车：没选中字段、选中的字段不显示 → 不动', () => {
    expect(fieldKeyAction({ order: ORDER, selectedKey: null, key: 'Enter', target: 'other' })).toBeNull();
    expect(
      fieldKeyAction({ order: ['contract_no'], selectedKey: 'plaintiff_name', key: 'Enter', target: 'other' }),
    ).toBeNull();
  });

  it('焦点在按钮上按回车 → 交给按钮本身（点值即编辑、点反馈即反馈），不另行处理', () => {
    expect(
      fieldKeyAction({ order: ORDER, selectedKey: 'contract_no', key: 'Enter', target: 'control' }),
    ).toBeNull();
  });

  it('正在编辑（焦点在输入框）时方向键与回车都不切换、不拦截', () => {
    for (const key of ['ArrowDown', 'ArrowUp', 'Enter'] as const) {
      expect(
        fieldKeyAction({ order: ORDER, selectedKey: 'contract_no', key, target: 'text' }),
      ).toBeNull();
    }
  });

  it('其他按键 → 不处理', () => {
    expect(
      fieldKeyAction({ order: ORDER, selectedKey: 'contract_no', key: 'ArrowLeft', target: 'other' }),
    ).toBeNull();
  });
});
