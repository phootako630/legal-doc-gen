// 起诉状预览的一段怎么显示：各段落类型的版式、填空与提醒标记拆成着色片段、受理机构的下划线范围。
// 段落类型由后端给；版式与下载的 Word 一致，改的时候和后端 complaint_docx.py 的 _STYLES 一起改。
import type { CSSProperties } from 'react';
import type { ParagraphKind } from './types';

/** 缩进按字算（em）；正文字号、行距、字体在 index.css 的 .a4-paper */
export const PARAGRAPH_STYLES: Record<ParagraphKind, CSSProperties> = {
  title: { textAlign: 'center', fontSize: `${24 / 14}em` },
  party: { fontWeight: 'bold' },
  party_detail: { textIndent: '3em' },
  heading: { fontWeight: 'bold' },
  claim: { textIndent: '2em' },
  body: { textAlign: 'justify', textIndent: '2em' },
  salutation: { textIndent: '2em' },
  addressee: {},
  signature: { textAlign: 'right' },
  date: { textAlign: 'right' },
  blank: {},
};

export type SegType = 'normal' | 'filled' | 'missing' | 'conflict' | 'uncertain';

export interface Seg {
  text: string;
  type: SegType;
}

/** 待核实的值前面加的图标，只给预览看，Word 里没有 */
const UNCERTAIN_ICON = '⚠️ ';

// 字符类里的 ⚠️（⚠ + U+FE0F）有意作为两个码位排除，规则误报，故豁免
const HIGHLIGHT_RE =
  // eslint-disable-next-line no-misleading-character-class
  /【高亮缺失：([^】]*)】|【待补充】|【高亮冲突：([^】]*)】|⚠️\s*待核实[：:]\s*([^【⚠️\n]*)/g;

function parseMarks(text: string): Seg[] {
  const segs: Seg[] = [];
  let last = 0;

  for (const m of text.matchAll(HIGHLIGHT_RE)) {
    const start = m.index!;
    if (start > last) segs.push({ text: text.slice(last, start), type: 'normal' });

    if (m[1] !== undefined)      segs.push({ text: m[1] || '待补充',   type: 'missing' });
    else if (m[0] === '【待补充】') segs.push({ text: '待补充',           type: 'missing' });
    else if (m[2] !== undefined) segs.push({ text: m[2],              type: 'conflict' });
    else                         segs.push({ text: UNCERTAIN_ICON + m[3].trim(), type: 'uncertain' });

    last = start + m[0].length;
  }

  if (last < text.length) segs.push({ text: text.slice(last), type: 'normal' });
  return segs;
}

// 渲染器把每个填空值包在 ⟦…⟧ 里：填空处浅黄底（与 Word 文件的黄色高亮一致），
// 其中的缺失 / 冲突 / 待核实标记仍按原配色显示
const FILL_RE = /⟦([^⟧]*)⟧/g;

/** 把一段文字拆成着色片段 */
export function parseSegments(text: string): Seg[] {
  const segs: Seg[] = [];
  let last = 0;
  for (const m of text.matchAll(FILL_RE)) {
    const start = m.index!;
    if (start > last) segs.push(...parseMarks(text.slice(last, start)));
    for (const seg of parseMarks(m[1])) {
      segs.push(seg.type === 'normal' ? { ...seg, type: 'filled' } : seg);
    }
    last = start + m[0].length;
  }
  if (last < text.length) segs.push(...parseMarks(text.slice(last)));
  return segs;
}

const COURT_SUFFIX = '人民法院';

/**
 * 受理机构一段里的片段拆成 [不划线, 划线, 不划线]：法院只划地名、「人民法院」不划，仲裁机构整个名称划；
 * 不以「人民法院」结尾的法院划整个名称（系统现状，律师未明确）；待核实的 ⚠️ 不是名称，也不划
 */
export function splitUnderline(text: string): [string, string, string] {
  const icon = text.startsWith(UNCERTAIN_ICON) ? UNCERTAIN_ICON : '';
  const suffix = text.endsWith(COURT_SUFFIX) ? COURT_SUFFIX : '';
  return [icon, text.slice(icon.length, text.length - suffix.length), suffix];
}
