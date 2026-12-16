// 审核工作区视图模型（#246，规格 #251「审核工作区视图模型」）：纯函数，输入案件状态、律师修改、当前选中字段，
// 输出材料面板要显示的内容。界面组件只按它的输出渲染，不自己判断显示哪份材料、哪一页。
import type { CaseState, HighlightBox } from './types';
import { wordPageView, wordTextUrl, wordTextView, type WordTextView } from './word-material';

export interface WorkspaceInput {
  caseState: Pick<CaseState, 'run_id' | 'material_locations'>;
  /** 律师修改（字段 key → 值）。本片不影响材料面板，修改标注见 #256 */
  edits: Record<string, string>;
  selectedKey: string | null;
}

/** 材料面板显示的内容：上传材料的某一页 */
export interface MaterialPageView {
  kind: 'page';
  fieldKey: string;
  /** 材料下载接口地址：只含会话编号与不透明材料引用，不含文件名 */
  materialUrl: string;
  page: number;
  /**
   * 这一页上命中位置的高亮框（#252，PDF 坐标，跨行时每行一个；命中多处时每处都有框，按在文字里的先后排列，
   * 互不相连）；没有框（扫描页、等价命中、后端坐标搜不中）时不给，
   * 材料面板只跳页。框只由后端按锚定结果在文字层里搜出，前端不用 PDF.js 自己搜文字补框：两边提取文字的方式
   * 不同，搜到的位置会和后端锚定结果对不上
   */
  boxes?: HighlightBox[];
  /** 材料页上方的提示（原文未找到的待核实字段：这一页没有找到这个值，#254）；没有时不给 */
  notice?: string;
  /**
   * Word 材料（#247）：显示系统读出的文字，不是 PDF 页；这时 materialUrl 是取 Word 文字的地址、page 为 1、
   * 不给 boxes。提示（notice）照常显示在文字上方
   */
  word?: WordTextView;
}

/** 缺失字段列出的一份上传材料（#254）：读过 / 没读过的页，能在面板查看的给下载地址，律师点页码跳过去 */
export interface MissingMaterialView {
  name: string;
  /** 材料下载接口地址（Word 为取文字的地址）；面板打不开的材料（暂存开关关闭时的文字版 PDF）不给，只列页 */
  materialUrl?: string;
  read: number[];
  unread: number[];
  /** Word（#247）：点页码时显示系统读出的文字 */
  word?: true;
  /** 名字旁的标注：面板打不开的材料标「无法在线打开」（PR #299 维护者决定第 1 点）；能打开的不给 */
  tag?: string;
}

/** 缺失字段的材料面板（#254）：没有页可跳，提示系统未找到，列出每份上传材料读过 / 没读过的页 */
export interface MaterialMissingView {
  kind: 'missing';
  fieldKey: string;
  message: string;
  materials: MissingMaterialView[];
}

/** 材料面板不显示材料页，只显示提示文字 */
export interface MaterialEmptyView {
  kind: 'empty';
  message: string;
}

// 后续各片在这里扩展：冲突来源（#255）、律师修改与派生标注（#256）、键盘切换（#258）
export type MaterialPanelView = MaterialPageView | MaterialMissingView | MaterialEmptyView;

/** 没有定位的字段（暂存开关关闭时的文字版 PDF、冲突、派生等）显示的提示 */
export const NO_MATERIAL_PAGE = '暂无可查看的材料页';

/** 缺失字段的提示（#243 决定的用词） */
export const FIELD_NOT_FOUND = '系统未找到此字段';

/** 原文未找到的待核实字段跳到模型出处写的页时，材料页上方的提示（#243 决定的用词） */
export const VALUE_NOT_ON_PAGE = '系统在这一页没有找到这个值，请核对';

/** 原文未找到、出处没写页码或页码对不上材料时的提示（PR #299 维护者决定第 3 点） */
export const CITED_PAGE_UNAVAILABLE = '模型标注的出处没有可查看的页，请在材料中自行核对';

/** 原文未找到、出处写的材料在材料面板打不开时的提示（PR #299 维护者决定第 3 点） */
export const MATERIAL_CANNOT_OPEN = '这份材料无法在线打开';

/** 缺失字段的材料列表里，打不开的材料名字旁的标注（PR #299 维护者决定第 1 点） */
export const CANNOT_OPEN_TAG = '无法在线打开';

/** 还没有选中字段时的提示 */
export const PICK_A_FIELD = '点击左侧字段，这里显示它所在的上传材料页';

function materialUrl(runId: string, material: string): string {
  return `/api/case/${encodeURIComponent(runId)}/material/${encodeURIComponent(material)}`;
}

export function materialPanelView({ caseState, selectedKey }: WorkspaceInput): MaterialPanelView {
  if (!selectedKey) return { kind: 'empty', message: PICK_A_FIELD };
  const loc = caseState.material_locations?.[selectedKey];
  if (!loc) return { kind: 'empty', message: NO_MATERIAL_PAGE };
  if (loc.reason === 'missing') {
    return {
      kind: 'missing',
      fieldKey: selectedKey,
      message: FIELD_NOT_FOUND,
      materials: loc.materials.map(({ name, material, read, unread, word }) =>
        material
          ? word
            ? { name, materialUrl: wordTextUrl(materialUrl(caseState.run_id, material)), read, unread, word }
            : { name, materialUrl: materialUrl(caseState.run_id, material), read, unread }
          : { name, read, unread, tag: CANNOT_OPEN_TAG },
      ),
    };
  }
  if (loc.reason === 'not_found_unviewable') {
    const message = loc.cause === 'cannot_open' ? MATERIAL_CANNOT_OPEN : CITED_PAGE_UNAVAILABLE;
    return { kind: 'empty', message };
  }
  if (loc.word) {
    const url = wordTextUrl(materialUrl(caseState.run_id, loc.material));
    return wordPageView(selectedKey, url, loc.reason, loc.word);
  }
  const view: MaterialPageView = {
    kind: 'page',
    fieldKey: selectedKey,
    materialUrl: materialUrl(caseState.run_id, loc.material),
    page: loc.page,
  };
  // 原文未找到：这一页是模型出处写的页，值没在这里找到，不画框（后端也不给），只提示律师核对（#254）
  if (loc.reason === 'not_found') return { ...view, notice: VALUE_NOT_ON_PAGE };
  // 画不画框由后端按出处页是不是文字页、坐标搜不搜得到定（#252），与 normal / ocr_uncertain 无关
  return loc.boxes?.length ? { ...view, boxes: loc.boxes } : view;
}

/**
 * 缺失字段的读过 / 没读过页列表里，律师点了某份上传材料的某一页（#254）：显示这一页。字段不在这一页上，不画框、
 * 不提示；面板自己负责「返回列表」。
 */
export function missingFieldPageView(
  view: MaterialMissingView,
  url: string,
  page: number,
  word = false,
): MaterialPageView {
  const pageView: MaterialPageView = { kind: 'page', fieldKey: view.fieldKey, materialUrl: url, page };
  // Word（#247）：显示系统读出的文字，同样不标位置
  return word ? { ...pageView, word: wordTextView() } : pageView;
}

/** 律师选中字段后的选中状态，以及要上报的「查看字段材料」事件 */
export interface FieldSelection {
  selectedKey: string;
  reportField: string | null;
}

/**
 * 每次选中一个字段报一次「查看字段材料」（#244 统计用，只带字段 key）；再点已选中的字段（如点值去编辑）不算新的
 * 一次。事件与材料下载分开：PDF.js 对一份材料发多次分段请求，不影响计数。
 */
export function selectField(current: string | null, next: string): FieldSelection {
  return { selectedKey: next, reportField: next === current ? null : next };
}

/**
 * 按键时焦点在哪：text 为输入框（正在编辑字段值）；control 为行内按钮等可操作控件；other 为字段行或表格本身
 */
export type FieldKeyTarget = 'text' | 'control' | 'other';

export interface FieldKeyInput {
  /** 审核页显示的字段 key，按显示顺序（分组后、「只看需处理的」筛过），不显示的字段不在里面 */
  order: readonly string[];
  selectedKey: string | null;
  key: string;
  target: FieldKeyTarget;
}

/**
 * 键盘逐项核对的结果：选中另一个字段（材料面板跟着跳）、开始编辑当前字段，或到首尾停在原处
 * （stay：选中不变，但仍拦下方向键，不让表格被浏览器默认行为滚走、把选中行滚出视野）
 */
export type FieldKeyAction =
  | { kind: 'select'; key: string }
  | { kind: 'edit'; key: string }
  | { kind: 'stay' };

/**
 * 键盘逐项核对（#258）：↑ / ↓ 在审核页显示的字段之间切换，回车编辑当前字段；返回 null 表示不处理这个键，
 * 交给浏览器（如在输入框里移动光标、按钮自己响应回车）。
 * - 正在编辑时一律不处理：方向键照常移动光标，回车由输入框提交。
 * - 到第一个 / 最后一个再按不绕回另一头：律师从上到下核对到底，不会被悄悄带回开头。
 * - 还没选中、或选中的字段已不显示（如勾了「只看需处理的」）时，↑ / ↓ 都从第一个显示的字段开始。
 * - 焦点在按钮上按回车交给按钮本身：值按钮点了就是编辑，「反馈」按钮按回车应打开反馈而不是编辑。
 */
export function fieldKeyAction({
  order,
  selectedKey,
  key,
  target,
}: FieldKeyInput): FieldKeyAction | null {
  if (target === 'text' || order.length === 0) return null;
  const index = selectedKey === null ? -1 : order.indexOf(selectedKey);
  if (key === 'Enter') {
    return target === 'other' && index >= 0 ? { kind: 'edit', key: order[index] } : null;
  }
  if (key !== 'ArrowDown' && key !== 'ArrowUp') return null;
  if (index < 0) return { kind: 'select', key: order[0] };
  const next = index + (key === 'ArrowDown' ? 1 : -1);
  return next >= 0 && next < order.length ? { kind: 'select', key: order[next] } : { kind: 'stay' };
}

/** 材料面板加载失败提示的统一开头，后面接原因和该怎么做 */
const LOAD_FAILED = '上传材料加载失败：';

/** 材料下载接口回 401（登录过期）时的提示：PDF.js 不走前端统一处理登录过期的逻辑，只能提示律师重新登录 */
export const MATERIAL_LOGIN_EXPIRED = `${LOAD_FAILED}登录已过期，请重新登录`;

/** 材料下载接口回 404（会话过期、不是本人的会话或材料已清除，接口不区分）时的提示 */
export const MATERIAL_EXPIRED = `${LOAD_FAILED}会话可能已过期，请刷新页面后重试`;

/** 材料下载接口回 5xx 时的提示 */
export const MATERIAL_SERVER_ERROR = `${LOAD_FAILED}服务器出错，请稍后重试`;

/** PDF.js 解析不了下载到的文件（InvalidPDFException）时的提示 */
export const MATERIAL_UNREADABLE = `${LOAD_FAILED}上传材料无法打开，请核对文件后重新上传`;

/** 其余加载失败（网络中断、其他 4xx 等）时的提示 */
export const MATERIAL_LOAD_FAILED = `${LOAD_FAILED}网络问题，请重试`;

/**
 * 上传材料加载失败时材料面板显示的提示，按原因区分（报错写明原因）。PDF.js 把下载接口的非 2xx 响应报成
 * ResponseException，带 HTTP 状态 status；文件解析不了报成 name 为 InvalidPDFException 的错误。这里按结构读
 * status / name，不引用 PDF.js，视图模型不把 PDF.js 带进入口 chunk。
 */
export function materialLoadErrorMessage(error: unknown): string {
  const { name, status } = (error ?? {}) as { name?: unknown; status?: unknown };
  if (status === 401) return MATERIAL_LOGIN_EXPIRED;
  if (status === 404) return MATERIAL_EXPIRED;
  if (typeof status === 'number' && status >= 500) return MATERIAL_SERVER_ERROR;
  if (name === 'InvalidPDFException') return MATERIAL_UNREADABLE;
  return MATERIAL_LOAD_FAILED;
}
