// 审核工作区里的 Word 材料（#247）：Word 不转 PDF，材料面板显示系统读出的文字（只读、保留段落换行），并标出字段值
// 所在的位置。标不标、标哪一处由后端按锚定结果算好（口径见后端 services/word_material：只标与字段值逐字相同的文字，
// 同一片段出现多处时标锚定取的那一处），前端不自己在文字里搜：自己搜会和锚定结果对不上（同 #252 不用 PDF.js 搜文字）。
// 这里是视图模型的 Word 分支（review-workspace 调用）和标出位置的切分，都是纯函数。
import type { MaterialPageView } from './review-workspace';
import type { MaterialLocation, WordTextLocation, WordTextRange } from './types';

/** Word 材料面板顶部的说明（#247） */
export const WORD_TEXT_NOTE = 'Word 材料显示的是系统读出的文字，排版、表格线、签章以原文件为准';

/** 原文未找到的待核实字段，出处是 Word 时的提示（Word 没有分页，不说「这一页」） */
export const WORD_VALUE_NOT_FOUND = '系统在这份材料里没有找到这个值，请核对';

/** 等价命中（金额、日期等写法不同）不标位置时的提示 */
export const WORD_WRITTEN_DIFFERENTLY =
  '原文写法与字段值不同（如金额、日期的写法），未标出位置，请在文中核对';

/** 字面命中却没能标出位置时的提示 */
export const WORD_NOT_MARKED = '未能在文中标出这个值的位置，请在文中核对';

/** Word 文字视图的内容：顶部说明、标出的位置、其余相同文字的处数说明 */
export interface WordTextView {
  note: string;
  /** 字段值在文字里的位置（UTF-16 下标）；不标时不给 */
  mark?: WordTextRange;
  /** 「文中另有 N 处相同文字」；只有一处或不标时不给 */
  repeats?: string;
}

/** 取 Word 文字的接口地址：材料地址后加 /text */
export function wordTextUrl(materialUrl: string): string {
  return `${materialUrl}/text`;
}

/** 只显示文字、不标位置的 Word 视图（缺失字段点页码、原文未找到） */
export function wordTextView(): WordTextView {
  return { note: WORD_TEXT_NOTE };
}

function unmarkedNotice(word: WordTextLocation): string | undefined {
  if (word.unmarked === 'equivalent') return WORD_WRITTEN_DIFFERENTLY;
  if (word.unmarked === 'not_located') return WORD_NOT_MARKED;
  return undefined;
}

/** 出处是 Word 的字段在材料面板显示什么（视图模型的 Word 分支） */
export function wordPageView(
  fieldKey: string,
  textUrl: string,
  reason: MaterialLocation['reason'],
  word: WordTextLocation,
): MaterialPageView {
  const view: MaterialPageView = {
    kind: 'page',
    fieldKey,
    materialUrl: textUrl,
    page: 1,
    word: wordTextView(),
  };
  // 原文未找到：这段文字里没有找到这个值，不标（后端也不给），只提示律师核对（同 PDF 的 #254）
  if (reason === 'not_found') return { ...view, notice: WORD_VALUE_NOT_FOUND };
  const { mark, others } = word;
  if (!mark) {
    const notice = unmarkedNotice(word);
    return notice ? { ...view, notice } : view;
  }
  const text: WordTextView = { ...wordTextView(), mark };
  if (others > 0) text.repeats = `文中另有 ${others} 处相同文字`;
  return { ...view, word: text };
}

/** 标出位置把文字切成的三段 */
export interface MarkedText {
  before: string;
  marked: string;
  after: string;
}

/**
 * 按标出的位置（UTF-16 下标）切文字；没有位置、位置为空或越界（文字与定位对不上）时返回 null，只显示文字、不标。
 */
export function splitAtMark(text: string, mark: WordTextRange | undefined): MarkedText | null {
  if (!mark) return null;
  const { start, end } = mark;
  if (!Number.isInteger(start) || !Number.isInteger(end)) return null;
  if (start < 0 || end <= start || end > text.length) return null;
  return { before: text.slice(0, start), marked: text.slice(start, end), after: text.slice(end) };
}
