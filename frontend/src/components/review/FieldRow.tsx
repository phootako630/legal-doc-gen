// 审核表格的单行（紧凑行高）：字段名 | 值（可点击编辑）| 来源（一行，悬停看全文）+ 页码 | 状态 Badge + 反馈按钮
import { useState, useRef, useEffect, useImperativeHandle, type Ref } from 'react';
import { Badge } from '@/components/ui/badge';
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip';
import { cn } from '@/lib/utils';
import type { ReviewField, FieldStatus } from '@/lib/types';
import { MessageSquareWarning, Pencil } from 'lucide-react';
import { sourcePageTarget } from '@/lib/source-page';
import { SourcePageButton } from './SourcePageButton';
import type { FieldRowHandle } from '@/hooks/useFieldKeyboard';

const STATUS_CONFIG: Record<FieldStatus, { label: string; className: string }> = {
  normal:        { label: '正常',   className: 'border-status-ok-border       bg-status-ok-bg       text-status-ok       hover:bg-status-ok-bg' },
  missing:       { label: '缺失',   className: 'border-status-missing-border  bg-status-missing-bg  text-status-missing  hover:bg-status-missing-bg' },
  conflict:      { label: '冲突',   className: 'border-status-conflict-border bg-status-conflict-bg text-status-conflict hover:bg-status-conflict-bg' },
  ocr_uncertain: { label: '待核实', className: 'border-status-review-border   bg-status-review-bg   text-status-review   hover:bg-status-review-bg' },
};

// 按状态着色的行背景（斑马纹叠加状态色）
const ROW_BG: Record<FieldStatus, { even: string; odd: string }> = {
  normal:        { even: 'bg-white',         odd: 'bg-muted/30' },
  missing:       { even: 'bg-status-missing-bg/70',  odd: 'bg-status-missing-bg' },
  conflict:      { even: 'bg-status-conflict-bg/70', odd: 'bg-status-conflict-bg' },
  ocr_uncertain: { even: 'bg-status-review-bg/70',   odd: 'bg-status-review-bg' },
};

interface FieldRowProps {
  field: ReviewField;
  onSave: (key: string, value: string) => void;
  isEven: boolean;
  /** 律师觉得该字段有问题时点「反馈」；不传则不显示按钮 */
  onFeedback?: (field: ReviewField) => void;
  /** 会话编号：有时出处是扫描件的字段可「查看原件」 */
  runId?: string;
  /** 能「查看原件」的文件名：出处点名这些文件的字段才可「查看原件」 */
  sourcePageFiles?: ReadonlySet<string>;
  /** 审核工作区（#246）：该行是否选中 */
  selected?: boolean;
  /** 审核工作区（#246）：点这一行选中字段，右侧「材料」显示所在页；传了就不显示「原件」弹窗按钮 */
  onSelect?: (key: string) => void;
  /** 审核工作区键盘逐项核对（#258）：字段表据此把焦点移到这一行、回车开始编辑 */
  ref?: Ref<FieldRowHandle>;
}

const NO_FILES: ReadonlySet<string> = new Set();

export function FieldRow({
  field,
  onSave,
  isEven,
  onFeedback,
  runId,
  sourcePageFiles = NO_FILES,
  selected = false,
  onSelect,
  ref,
}: FieldRowProps) {
  const displayValue = field.editedValue !== undefined ? field.editedValue : field.value;
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState('');
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const rowRef = useRef<HTMLTableRowElement>(null);
  // 审核工作区里用键盘提交 / 放弃编辑后，焦点回到这一行，律师可接着按 ↓ 核对下一个字段（#258）
  const refocusRow = useRef(false);

  const startEdit = () => { setDraft(displayValue ?? ''); setEditing(true); };

  const commit = () => {
    setEditing(false);
    if (draft !== (displayValue ?? '')) onSave(field.key, draft);
  };

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === 'Escape') {
      refocusRow.current = !!onSelect;
      setEditing(false);
    } else if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      refocusRow.current = !!onSelect;
      commit();
    }
  };

  useEffect(() => {
    if (editing) inputRef.current?.focus();
    else if (refocusRow.current) rowRef.current?.focus({ preventScroll: true });
    refocusRow.current = false;
  }, [editing]);

  useImperativeHandle(ref, () => ({
    focus: () => {
      rowRef.current?.focus({ preventScroll: true });
      rowRef.current?.scrollIntoView({ block: 'nearest' });
    },
    startEdit,
  }));

  const cfg = STATUS_CONFIG[field.status];
  const bg  = ROW_BG[field.status];
  const isEdited = field.editedValue !== undefined;
  // 审核工作区打开时材料在右侧面板看，不再弹「原件」窗口
  const pageTarget = runId && !onSelect ? sourcePageTarget(field, sourcePageFiles) : null;

  return (
    <tr
      ref={rowRef}
      // 可被键盘选中后获得焦点（不进 Tab 顺序）；滚到可见时让出吸顶的表头与分组标题
      tabIndex={onSelect ? -1 : undefined}
      className={cn(
        'group border-b border-border/60 transition-colors last:border-0',
        isEven ? bg.even : bg.odd,
        onSelect && 'cursor-pointer scroll-mt-[4.5rem] scroll-mb-2',
        selected &&
          'shadow-[inset_3px_0_0_var(--color-primary)] outline outline-1 -outline-offset-1 outline-primary/40',
      )}
      onClick={onSelect ? () => onSelect(field.key) : undefined}
      aria-selected={onSelect ? selected : undefined}
    >
      {/* 字段名 */}
      <td className="py-2 pl-4 pr-3 align-top">
        {/* 字段名列定宽，长名称（如「引用的付款节点（写入起诉状）」）换行，不压到值列 */}
        <span className="block break-words text-sm font-medium leading-snug text-foreground/80">
          {field.label}
        </span>
      </td>

      {/* 值（可编辑） */}
      <td className="px-3 py-1.5 align-top min-w-0">
        {editing ? (
          <textarea
            ref={inputRef}
            value={draft}
            aria-label={`编辑${field.label}`}
            onChange={(e) => setDraft(e.target.value)}
            onBlur={commit}
            onKeyDown={handleKeyDown}
            rows={Math.max(2, (draft.match(/\n/g)?.length ?? 0) + 1)}
            className="w-full resize-none rounded-md border border-primary bg-white px-2.5 py-1.5 text-sm tabular-nums shadow-sm outline-none ring-2 ring-primary/25"
          />
        ) : (
          <button
            type="button"
            onClick={startEdit}
            title="点击编辑"
            className="group/val flex w-full items-start gap-1.5 rounded-md px-1.5 py-0.5 text-left hover:bg-white/80 hover:shadow-sm transition-all"
          >
            <span
              className={cn(
                'flex-1 break-words text-sm tabular-nums',
                !displayValue && 'text-status-missing/70',
                isEdited && 'font-medium text-primary',
              )}
            >
              {displayValue ?? '【待补充】'}
            </span>
            <Pencil className="mt-0.5 h-3 w-3 shrink-0 text-muted-foreground/0 transition-all group-hover/val:text-primary/40" />
          </button>
        )}
      </td>

      {/* 来源（hover 显示完整文本）；页码为后端逐页锚定验证所得 */}
      <td className="px-3 py-2 align-top">
        {field.src ? (
          <div className="flex items-center gap-1.5">
            <Tooltip>
              <TooltipTrigger
                render={<span className="min-w-0 flex-1 truncate cursor-default text-xs text-muted-foreground" />}
              >
                {field.src}
              </TooltipTrigger>
              <TooltipContent
                side="left"
                className="max-w-72 whitespace-pre-wrap break-words text-xs leading-relaxed"
              >
                {field.src}
              </TooltipContent>
            </Tooltip>
            {pageTarget && runId ? (
              <SourcePageButton
                runId={runId}
                fieldKey={field.key}
                fieldLabel={field.label}
                target={pageTarget}
              />
            ) : field.page != null && (
              <Badge
                variant="outline"
                className="w-fit shrink-0 border-sky-200 bg-sky-50 px-1.5 py-0 text-xs font-normal text-sky-700"
              >
                {onSelect ? `材料第 ${field.page} 页` : `第 ${field.page} 页`}
              </Badge>
            )}
          </div>
        ) : (
          <span className="text-xs text-muted-foreground/40">—</span>
        )}
      </td>

      {/* Badge */}
      <td className="py-2 pr-4 align-top">
        {/* 徽标与「反馈」上下排，状态列保持窄，把宽度留给值列 */}
        <div className="flex flex-col items-start gap-1">
        <Badge variant="outline" className={cn('text-xs font-semibold px-1.5 py-0.5', cfg.className)}>
          {cfg.label}
        </Badge>
        {/* 常驻但低调：律师不熟悉“悬停才出现”的按钮，所以始终可见，悬停时加深 */}
        {onFeedback && (
          <button
            type="button"
            onClick={(e) => {
              // 点「反馈」不算选中字段：不切到「材料」标签，也不报「查看字段材料」（#246）
              e.stopPropagation();
              onFeedback(field);
            }}
            title={`反馈「${field.label}」的问题`}
            aria-label={`反馈「${field.label}」的问题`}
            className="flex items-center gap-0.5 text-xs text-muted-foreground/60 transition-colors hover:text-primary group-hover:text-muted-foreground focus-visible:text-primary"
          >
            <MessageSquareWarning className="h-3 w-3" />
            反馈
          </button>
        )}
        </div>
      </td>
    </tr>
  );
}
