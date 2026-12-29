// 起诉状全文预览：按后端给的段落类型排版，与下载的 Word 基本一致（不模拟分页和页码）；填空与提醒标记按类型着色
import {
  PARAGRAPH_STYLES,
  parseSegments,
  splitUnderline,
  type SegType,
} from '@/lib/complaint-paragraph';
import type { ComplaintParagraph } from '@/lib/types';
import { cn } from '@/lib/utils';

const SEG_CLASS: Record<SegType, string> = {
  normal:    '',
  filled:    'rounded-sm bg-yellow-100 px-0.5 text-inherit dark:bg-yellow-900/40',
  missing:   'rounded-sm bg-red-100 px-0.5 text-red-800 ring-1 ring-red-200',
  conflict:  'rounded-sm bg-orange-100 px-0.5 text-orange-800 ring-1 ring-orange-200',
  uncertain: 'rounded-sm bg-amber-100 px-0.5 text-amber-800 ring-1 ring-amber-200',
};

/** 受理机构名称带下划线 */
function Addressee({ text }: { text: string }) {
  const [before, name, after] = splitUnderline(text);
  return (
    <>
      {before}
      {name && <u className="underline-offset-4">{name}</u>}
      {after}
    </>
  );
}

function Paragraph({ kind, text }: ComplaintParagraph) {
  return (
    <p style={PARAGRAPH_STYLES[kind]}>
      {kind === 'blank' && <br />}
      {parseSegments(text).map((seg, i) => {
        const content = kind === 'addressee' ? <Addressee text={seg.text} /> : seg.text;
        return seg.type === 'normal' ? (
          <span key={i}>{content}</span>
        ) : (
          <mark key={i} className={cn('not-italic', SEG_CLASS[seg.type])}>
            {content}
          </mark>
        );
      })}
    </p>
  );
}

/** 外层要有 @container：纸张的字号随可用宽度缩放（index.css 的 .a4-paper） */
export function ComplaintPreview({ paragraphs }: { paragraphs: ComplaintParagraph[] }) {
  return (
    <div className="a4-paper mx-auto">
      {paragraphs.map((p, i) => (
        <Paragraph key={i} {...p} />
      ))}
    </div>
  );
}
