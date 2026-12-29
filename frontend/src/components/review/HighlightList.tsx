// 重点提示：解析后端 highlight_list 文本（分析时模型写的，不重写），按关键词分色显示；律师改过字段后上方加提示（#216）
import { HIGHLIGHT_OUTDATED_NOTE } from '@/lib/live-validations';
import { cn } from '@/lib/utils';

function classifyLine(line: string): string {
  const t = line.toLowerCase();
  if (t.includes('缺失') || t.includes('null') || t.includes('待补充') || t.includes('未找到')) {
    return 'text-status-missing before:bg-status-missing';
  }
  if (t.includes('冲突') || t.includes('不一致') || t.includes('差异')) {
    return 'text-status-conflict before:bg-status-conflict';
  }
  if (t.includes('ocr') || t.includes('扫描') || t.includes('识别')) {
    return 'text-status-review before:bg-status-review';
  }
  if (t.includes('联网') || t.includes('查询')) {
    return 'text-muted-foreground before:bg-muted-foreground/50';
  }
  return 'text-foreground/80 before:bg-foreground/30';
}

interface HighlightListProps {
  highlightList: string;
  /** 律师改过字段：提示列表基于分析时的数据 */
  edited?: boolean;
}

export function HighlightList({ highlightList, edited = false }: HighlightListProps) {
  const lines = highlightList
    .split('\n')
    .map((l) => l.replace(/^[-*]\s*/, '').trim())
    .filter(Boolean);

  if (lines.length === 0) {
    return <p className="text-sm text-muted-foreground">没有需要特别留意的</p>;
  }

  return (
    <div>
      {edited && <p className="mb-2 text-xs text-status-review">{HIGHLIGHT_OUTDATED_NOTE}</p>}
      <ul className="flex flex-col gap-2">
        {lines.map((line, idx) => {
          const colorClass = classifyLine(line);
          return (
            <li
              key={idx}
              className={cn(
                'relative pl-4 text-sm leading-relaxed',
                "before:absolute before:left-0 before:top-[7px] before:h-1.5 before:w-1.5 before:rounded-full before:content-['']",
                colorClass,
              )}
            >
              {line}
            </li>
          );
        })}
      </ul>
    </div>
  );
}
