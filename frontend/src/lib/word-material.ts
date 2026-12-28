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

/**
 * 值命中却没标出位置时的说明（#256 画框说明的同一类别：equivalent 写法不同、no_coords 没能标出），Word 没有分页，
 * 说「文中」不说「本页」；与 PDF 的说明一样经材料面板的提示层（MaterialNotice 的 notes）显示
 */
export const WORD_UNMARKED_NOTES: Record<'equivalent' | 'no_coords', string> = {
  equivalent: '原文写法与左侧内容不同，未标出位置，请在文中核对',
  no_coords: '未能在文中标出位置，请在文中核对',
};

/** 同一片段在文中出现多处、标出了锚定取的那一处时的说明（#247，对应 PDF 的「本页有 N 处相同文字」） */
export function wordRepeatsNote(others: number): string {
  return `文中另有 ${others} 处相同文字，高亮的是系统取的那一处，请核对`;
}

/** Word 文字视图的内容：顶部说明与标出的位置 */
export interface WordTextView {
  note: string;
  /** 字段值在文字里的位置（UTF-16 下标）；不标时不给 */
  mark?: WordTextRange;
}

/** 取 Word 文字的接口地址：材料地址后加 /text */
export function wordTextUrl(materialUrl: string): string {
  return `${materialUrl}/text`;
}

/** 只显示文字、不标位置的 Word 视图（缺失字段点页码、原文未找到） */
export function wordTextView(): WordTextView {
  return { note: WORD_TEXT_NOTE };
}

/** 标注说明：没标出的原因（后端 unmarked 换成画框说明的类别），或标出了且文中另有相同文字 */
function wordNotes(word: WordTextLocation): string[] {
  if (word.unmarked === 'equivalent') return [WORD_UNMARKED_NOTES.equivalent];
  if (word.unmarked === 'not_located') return [WORD_UNMARKED_NOTES.no_coords];
  return word.mark && word.others > 0 ? [wordRepeatsNote(word.others)] : [];
}

/**
 * 出处是 Word 的字段（或冲突来源、同等命中候选）在材料面板显示什么（视图模型的 Word 分支）。reason 为 null 时
 * 按值命中处理（冲突来源、同等命中候选里没有单独的依据）
 */
export function wordPageView(
  fieldKey: string,
  textUrl: string,
  reason: MaterialLocation['reason'] | null,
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
  const shown = word.mark ? { ...view, word: { ...wordTextView(), mark: word.mark } } : view;
  const notes = wordNotes(word);
  return notes.length ? { ...shown, notes } : shown;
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
