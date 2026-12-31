// 审核表格的单行（紧凑行高）：字段名 | 值（可点击编辑）| 来源（一行，全文在选中后的材料面板标题条，悬停也能看）+ 页码 | 状态 + 反馈按钮
import { useState, useRef, useEffect, useImperativeHandle, type Ref } from 'react';
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip';
import { changedDraft } from '@/lib/draft';
import { sourceText } from '@/lib/source-text';
import { cn } from '@/lib/utils';
import type { ReviewField, FieldStatus } from '@/lib/types';
import { MessageSquareWarning, Pencil } from 'lucide-react';
import type { FieldRowHandle } from '@/hooks/useFieldKeyboard';
import { FieldStatusBadge } from './FieldStatusBadge';
import { NewValue } from './NewValue';

// 按状态着色的行背景（斑马纹叠加状态色）
const ROW_BG: Record<FieldStatus, { even: string; odd: string }> = {
  normal:        { even: 'bg-card',          odd: 'bg-muted/30' },
  missing:       { even: 'bg-status-missing-bg/70',  odd: 'bg-status-missing-bg' },
  conflict:      { even: 'bg-status-conflict-bg/70', odd: 'bg-status-conflict-bg' },
  ocr_uncertain: { even: 'bg-status-review-bg/70',   odd: 'bg-status-review-bg' },
};

/**
 * 选中行：左侧主题色竖条 + 主题色浅底（与标题条 bg-primary/5 同浓度），和材料面板顶部标题条一致。浅底不换掉 bg-*：
 * 行底色承载状态（缺失红、待核实黄、冲突橙），浅底是一层铺满整行的内阴影（spread 取 100vmax），叠在状态底色之上、
 * 文字之下，状态色仍透得出来；与竖条写在同一个 box-shadow 里（竖条在前，画在最上层），不加 DOM、不靠伪元素
 * （tr 上定位伪元素不稳）。类名须是一整串（Tailwind 按源码字面量生成样式，拆开拼接扫不到），故超出行宽
 */
const SELECTED_SHADOW =
  'shadow-[inset_3px_0_0_var(--color-primary),inset_0_0_0_100vmax_color-mix(in_oklab,var(--color-primary)_5%,transparent)]';

interface FieldRowProps {
  field: ReviewField;
  /** value 为 undefined 是去掉律师的修改，用系统的值 */
  onSave: (key: string, value: string | undefined) => void;
  /** 补充材料后系统给出了和律师改的不同的值：律师改过的这一行给「改用新值」 */
  hasNewValue?: boolean;
  isEven: boolean;
  /** 律师觉得该字段有问题时点「反馈问题」；不传则不显示按钮 */
  onFeedback?: (field: ReviewField) => void;
  /** 审核工作区（#246）：该行是否选中 */
  selected: boolean;
  /** 审核工作区（#246）：点这一行选中字段，右侧「材料」显示所在页 */
  onSelect: (key: string) => void;
  /** 页码下的补充说明：材料拆自合并文件时注明「合并文件第 N 页」 */
  pageNote?: string | null;
  /** 审核工作区键盘逐项核对（#258）：字段表据此把焦点移到这一行、回车开始编辑 */
  ref?: Ref<FieldRowHandle>;
}

export function FieldRow({
  field,
  onSave,
  hasNewValue,
  isEven,
  onFeedback,
  selected,
  onSelect,
  pageNote,
  ref,
}: FieldRowProps) {
  const displayValue = field.editedValue !== undefined ? field.editedValue : field.value;
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState('');
  // 打开编辑框时的值：编辑期间这一行可能被系统刷新（#422），有没有改过按它比
  const [opened, setOpened] = useState('');
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const rowRef = useRef<HTMLTableRowElement>(null);
  // 用键盘提交 / 放弃编辑后，焦点回到这一行，律师可接着按 ↓ 核对下一个字段（#258）
  const refocusRow = useRef(false);

  const startEdit = () => {
    setDraft(displayValue ?? '');
    setOpened(displayValue ?? '');
    setEditing(true);
  };

  const commit = () => {
    setEditing(false);
    const changed = changedDraft(opened, draft);
    if (changed !== null) onSave(field.key, changed);
  };

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === 'Escape') {
      refocusRow.current = true;
      setEditing(false);
    } else if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      refocusRow.current = true;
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

  const bg  = ROW_BG[field.status];
  const isEdited = field.editedValue !== undefined;

  return (
    <tr
      ref={rowRef}
      // 可被键盘选中后获得焦点（不进 Tab 顺序）；滚到可见时让出吸顶的表头与分组标题
      tabIndex={-1}
      className={cn(
        'group border-b border-border/60 transition-colors last:border-0',
        isEven ? bg.even : bg.odd,
        'cursor-pointer scroll-mt-[4.5rem] scroll-mb-2',
        selected && [SELECTED_SHADOW, 'outline outline-1 -outline-offset-1 outline-primary/40'],
      )}
      onClick={() => onSelect(field.key)}
      aria-selected={selected}
    >
      {/* 字段名 */}
      <td className="py-2 pl-4 pr-3 align-top">
        {/* 字段名列定宽，长名称（如「引用的付款节点（写入起诉状）」）换行，不压到值列 */}
        <span className="block break-words text-sm font-medium text-foreground/80">
          {field.label}
        </span>
      </td>

      {/* 值（可编辑） */}
      <td className="px-3 py-2 align-top min-w-0">
        <div className="flex flex-col gap-1">
          {editing ? (
            <textarea
              ref={inputRef}
              value={draft}
              aria-label={`编辑${field.label}`}
              onChange={(e) => setDraft(e.target.value)}
              onBlur={commit}
              onKeyDown={handleKeyDown}
              rows={Math.max(2, (draft.match(/\n/g)?.length ?? 0) + 1)}
              className="w-full resize-none rounded-lg border border-primary bg-card px-2 py-1 text-sm tabular-nums outline-none ring-3 ring-ring/50"
            />
          ) : (
            <button
              type="button"
              onClick={startEdit}
              title="点击编辑"
              className="group/val flex w-full items-start gap-1.5 rounded-md text-left outline-none focus-visible:ring-3 focus-visible:ring-ring/50"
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
              <Pencil className="mt-1.5 h-3.5 w-3.5 shrink-0 text-muted-foreground/0 transition-all group-hover/val:text-primary/40" />
            </button>
          )}
          {isEdited && hasNewValue && (
            <NewValue value={field.value} onUse={() => onSave(field.key, undefined)} />
          )}
        </div>
      </td>

      {/* 来源（hover 显示完整文本）；页码为后端逐页锚定验证所得 */}
      <td className="px-3 py-2 align-top">
        {field.src ? (
          <div className="flex items-center gap-1.5">
            <Tooltip>
              <TooltipTrigger
                render={<span className="min-w-0 flex-1 truncate cursor-default text-xs text-muted-foreground" />}
              >
                {sourceText(field.src)}
              </TooltipTrigger>
              <TooltipContent
                side="left"
                className="max-w-72 whitespace-pre-wrap break-words text-xs leading-relaxed"
              >
                {sourceText(field.src)}
              </TooltipContent>
            </Tooltip>
            {field.page != null && (
              <span className="shrink-0 text-xs text-muted-foreground">材料第 {field.page} 页</span>
            )}
          </div>
        ) : (
          <span className="text-xs text-muted-foreground/40">—</span>
        )}
        {pageNote && <p className="mt-0.5 text-right text-xs text-muted-foreground">{pageNote}</p>}
      </td>

      {/* 状态 */}
      <td className="py-2 pr-4 align-top">
        {/* 状态与「反馈问题」上下排，状态列保持窄，把宽度留给值列 */}
        <div className="flex flex-col items-start gap-1">
        <FieldStatusBadge status={field.status} />
        {/* 常驻但低调：律师不熟悉“悬停才出现”的按钮，所以始终可见，悬停时加深 */}
        {onFeedback && (
          <button
            type="button"
            onClick={(e) => {
              // 点「反馈问题」不算选中字段：不切到「材料」标签，也不报「查看字段材料」（#246）
              e.stopPropagation();
              onFeedback(field);
            }}
            title={`反馈「${field.label}」的问题`}
            aria-label={`反馈问题：${field.label}`}
            className="inline-flex items-center gap-1 rounded-sm text-xs text-muted-foreground/60 transition-colors outline-none hover:text-primary group-hover:text-muted-foreground focus-visible:text-primary focus-visible:ring-3 focus-visible:ring-ring/50"
          >
            <MessageSquareWarning className="size-3.5 shrink-0" />
            反馈问题
          </button>
        )}
        </div>
      </td>
    </tr>
  );
}
