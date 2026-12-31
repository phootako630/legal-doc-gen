// 拆分合并文件（材料确认页）的纯函数：分段的增删改与归并、要不要提示律师拆分、拆分结果并回材料列表。
// 分段（Section）按页码首尾相接、覆盖全部页，所以不会漏页；错放的页单独成段后归入（joinTo）它所属的那份材料
import type { DocType, ParsedFile, SplitPiece } from './types';

export interface Section {
  start: number;
  end: number;
  type: DocType;
  /** 归入哪份材料：那份材料首段的起始页；null 表示自己就是一份材料的首段 */
  joinTo: number | null;
}

const rootOf = (s: Section): number => s.joinTo ?? s.start;

/** 归入 from 的各段改为归入 to */
function repoint(sections: Section[], from: number, to: number): Section[] {
  return sections.map((s) => (s.joinTo === from ? { ...s, joinTo: to === s.start ? null : to } : s));
}

/** 连续页码 → 段：[3, 4, 5, 9] → [[3, 5], [9, 9]] */
function runsOf(pages: number[]): [number, number][] {
  const runs: [number, number][] = [];
  for (const n of pages) {
    const last = runs[runs.length - 1];
    if (last && n === last[1] + 1) last[1] = n;
    else runs.push([n, n]);
  }
  return runs;
}

/** 页码列表的写法：「3–5、9」 */
export function pageList(pages: number[]): string {
  return runsOf(pages)
    .map(([a, b]) => (a === b ? `${a}` : `${a}–${b}`))
    .join('、');
}

export function pageRange(start: number, end: number): string {
  return start === end ? `第 ${start} 页` : `第 ${start}–${end} 页`;
}

/** 弹窗打开时预先填的是不是系统建议的分界：拆分过的填律师上次的划分 */
export function startsFromSuggestion(material: ParsedFile, parts: ParsedFile[]): boolean {
  return parts.length <= 1 && (material.suggested_segments?.length ?? 0) > 1;
}

/** 弹窗打开时的分段：上次拆出的各份（含律师之后改过的类型）> 系统建议的 > 整份一段 */
export function initialSections(material: ParsedFile, parts: ParsedFile[]): Section[] {
  if (parts.length > 1) {
    return parts
      .flatMap((p) => {
        const runs = runsOf(p.origin?.pages ?? []);
        return runs.map(([start, end], i) => ({
          start,
          end,
          type: p.identified_type,
          joinTo: i === 0 ? null : runs[0][0],
        }));
      })
      .sort((a, b) => a.start - b.start);
  }
  if (material.suggested_segments?.length) {
    return material.suggested_segments.map((s) => ({ ...s, joinTo: null }));
  }
  return [{ start: 1, end: material.page_count, type: material.identified_type, joinTo: null }];
}

/** 从 page 起另起一份材料；新的一份先不定类型。page 已是某一段的首页时不变 */
export function splitAt(sections: Section[], page: number): Section[] {
  return sections.flatMap((s) =>
    page > s.start && page <= s.end
      ? [
          { ...s, end: page - 1 },
          { start: page, end: s.end, type: '未知' as const, joinTo: null },
        ]
      : [s],
  );
}

/** 取消第 index 段前面的分界，并回上一段；归入这一段的其他段跟着并过去 */
export function mergeWithPrevious(sections: Section[], index: number): Section[] {
  if (index < 1 || index >= sections.length) return sections;
  const gone = sections[index];
  const prev = sections[index - 1];
  const rest = sections.filter((_, i) => i !== index);
  // 上一段原本归入被并掉的这一段：合起来自成一份，类型用这一段的
  const kept =
    prev.joinTo === gone.start
      ? { ...prev, end: gone.end, type: gone.type, joinTo: null }
      : { ...prev, end: gone.end };
  rest[index - 1] = kept;
  return repoint(rest, gone.start, rootOf(kept));
}

/** 定类型：这一段自成一份材料 */
export function setSectionType(sections: Section[], index: number, type: DocType): Section[] {
  return sections.map((s, i) => (i === index ? { ...s, type, joinTo: null } : s));
}

/** 把第 index 段归入 root 起始的那份材料；原来归入这一段的也跟着归过去 */
export function joinSection(sections: Section[], index: number, root: number): Section[] {
  const { start } = sections[index];
  if (root === start) return sections;
  const joined = sections.map((s, i) => (i === index ? { ...s, joinTo: root } : s));
  return repoint(joined, start, root);
}

/** 各份材料的首段，按页码先后；下标 + 1 即「材料 N」 */
export function roots(sections: Section[]): Section[] {
  return sections.filter((s) => s.joinTo === null);
}

/** 这一段属于「材料 N」 */
export function materialNumber(sections: Section[], section: Section): number {
  return roots(sections).findIndex((r) => r.start === rootOf(section)) + 1;
}

/** 提交给后端的划分 */
export function toPieces(sections: Section[]): SplitPiece[] {
  return roots(sections).map((r) => ({
    type: r.type,
    ranges: sections
      .filter((s) => rootOf(s) === r.start)
      .map(({ start, end }) => ({ start, end })),
  }));
}

/** 可能合并了几份材料：两页以上的 PDF，且不是拆出来的那几份（要改分界，对整份合并文件重新拆） */
export function maybeMerged(m: ParsedFile): boolean {
  return !m.origin && m.page_count >= 2 && m.filename.toLowerCase().endsWith('.pdf');
}

/** 能拆分的材料：可能合并了几份、浏览器里还有这份文件的 */
export function canSplit(m: ParsedFile): boolean {
  return m.upload_index != null && maybeMerged(m);
}

// 审批表通常 1–5 页，系统最多识别 8 页（后端 AGENT_MAX_APPROVAL_OCR_PAGES）：再长多半是合并文件，后面的页不会被读
const MAX_APPROVAL_PAGES = 8;

/** 这份材料要不要提醒律师先拆分；不用提醒时返回 null */
export function splitHint(m: ParsedFile): string | null {
  if (!canSplit(m)) return null;
  const n = m.suggested_segments?.length ?? 0;
  if (n > 1) {
    return `这份文件里像是合并了 ${n} 份材料。系统对一份文件只按一种类型读取，不拆分会漏读，请先拆分`;
  }
  if (m.identified_type === '审批表' && m.page_count > MAX_APPROVAL_PAGES) {
    return `审批表通常只有几页，这份有 ${m.page_count} 页。如果后面是合同等其他材料，请先拆分，否则会漏读`;
  }
  return null;
}

/** 从同一份合并文件拆出的各份（没拆过就是它自己） */
export function partsOf(files: ParsedFile[], uploadIndex: number): ParsedFile[] {
  return files.filter((f) => f.upload_index === uploadIndex);
}

/** 用拆出的各份替换合并文件（或它上次拆出的各份），位置不变 */
export function replaceMaterial(
  files: ParsedFile[],
  original: ParsedFile,
  replacement: ParsedFile[],
): ParsedFile[] {
  const isPart = (f: ParsedFile) => f.upload_index === original.upload_index;
  const at = files.findIndex(isPart);
  if (at < 0) return files;
  const rest = files.filter((f) => !isPart(f));
  const tagged = replacement.map((f) => ({ ...f, upload_index: original.upload_index }));
  return [...rest.slice(0, at), ...tagged, ...rest.slice(at)];
}
