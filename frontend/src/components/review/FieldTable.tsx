// 字段审核表格：管理 ReviewField[] 状态，按组渲染 FieldRow；工具栏（计数、分组跳转、「只看需处理的」）+ 卡片内滚动、表头与分组标题吸顶
import { useState, useCallback, useImperativeHandle, useRef, forwardRef } from 'react';
import { FieldRow } from './FieldRow';
import { FieldTableToolbar } from './FieldTableToolbar';
import {
  applyEdits,
  buildReviewFields,
  collectEdits,
  withValidations,
} from '@/lib/build-review-fields';
import { attentionView, groupReviewFields, needsAttention } from '@/lib/field-groups';
import { useFieldKeyboard } from '@/hooks/useFieldKeyboard';
import type { SelectVia } from '@/lib/material-view-report';
import type { ExtractedFields, ReviewField, ValidationCheck } from '@/lib/types';

export interface FieldTableHandle {
  getEditedFields: () => ExtractedFields;
}

interface FieldTableProps {
  extractedFields: ExtractedFields;
  /** 当前校验结论：律师改字段后重算的（#216），冲突标记随之刷新 */
  validations?: ValidationCheck[];
  /** 行内「反馈」按钮回调；不传则不显示 */
  onFeedback?: (field: ReviewField) => void;
  /** 之前已做的修改（字段 key → 值）：从预览页返回时恢复 */
  initialEdits?: Record<string, string>;
  /** 每次修改后回报全部修改，由流程状态保存 */
  onEditsChange?: (edits: Record<string, string>) => void;
  /** 会话编号：出处是扫描件的字段据此「查看原件」 */
  runId?: string;
  /** 能「查看原件」的文件名：判断字段能不能「查看原件」 */
  sourcePageFiles?: ReadonlySet<string>;
  /** 审核工作区（#246）：当前选中的字段；开关关闭时不传 */
  selectedKey?: string | null;
  /**
   * 审核工作区（#246）：律师点某行（via 省略）或用 ↑ / ↓ 切换（via 为 keyboard，#258）时选中该字段；
   * 传了即开关打开，不再显示「原件」弹窗按钮
   */
  onSelect?: (key: string, via?: SelectVia) => void;
}

export const FieldTable = forwardRef<FieldTableHandle, FieldTableProps>(
  function FieldTable(
    {
      extractedFields,
      validations = [],
      onFeedback,
      initialEdits,
      onEditsChange,
      runId,
      sourcePageFiles,
      selectedKey,
      onSelect,
    },
    ref,
  ) {
    const [rows, setRows] = useState<ReviewField[]>(() =>
      buildReviewFields(extractedFields, validations).map((r) =>
        initialEdits && r.key in initialEdits ? { ...r, editedValue: initialEdits[r.key] } : r,
      ),
    );
    // 分析时各字段的状态（「只看需处理的」据此保留分析时需处理的行）
    const [initialStatus] = useState(() => new Map(rows.map((r) => [r.key, r.status])));

    const handleSave = useCallback(
      (key: string, value: string) => {
        const next = rows.map((r) => (r.key === key ? { ...r, editedValue: value } : r));
        setRows(next);
        onEditsChange?.(collectEdits(next));
      },
      [rows, onEditsChange],
    );

    useImperativeHandle(ref, () => ({
      getEditedFields: () => applyEdits(extractedFields, rows),
    }));

    // 行状态按当前校验结论刷新冲突标记（律师改正后冲突消失、改出新冲突时标上）；rows 里留着分析时的状态
    const shown = withValidations(rows, extractedFields, validations);
    const counts = shown.reduce(
      (acc, r) => { acc[r.status] = (acc[r.status] ?? 0) + 1; return acc; },
      {} as Record<string, number>,
    );
    // 只看缺失 / 冲突 / 待核实的字段（规则见 attentionView）
    const [onlyAttention, setOnlyAttention] = useState(false);
    const attention = attentionView(shown, initialStatus, onlyAttention);
    const groups = groupReviewFields(attention.listed);
    // 键盘逐项核对（#258）：按显示顺序在列出的字段间切换，不显示的字段不会被选中
    const keyboard = useFieldKeyboard(
      groups.flatMap((g) => g.rows.map((r) => r.key)),
      selectedKey ?? null,
      onSelect,
    );

    const scrollRef = useRef<HTMLDivElement>(null);
    const theadRef = useRef<HTMLTableSectionElement>(null);
    const groupRefs = useRef<(HTMLTableSectionElement | null)[]>([]);
    // 只滚表格容器：scrollIntoView 会连带滚动外层页面，把工具栏顶到吸顶的顶栏下面
    const jumpTo = (i: number) => {
      const box = scrollRef.current;
      const target = groupRefs.current[i];
      if (!box || !target) return;
      const offset = target.getBoundingClientRect().top - box.getBoundingClientRect().top;
      const thead = theadRef.current?.offsetHeight ?? 0;
      box.scrollTo({ top: box.scrollTop + offset - thead, behavior: 'smooth' });
    };

    return (
      <div className="flex h-full min-h-0 flex-col">
        <FieldTableToolbar
          total={shown.length}
          counts={counts}
          attentionCount={attention.attentionCount}
          showToggle={attention.showToggle}
          onlyAttention={onlyAttention}
          onOnlyAttentionChange={setOnlyAttention}
          groups={groups.map((g) => ({ title: g.title, attention: g.rows.filter(needsAttention).length }))}
          onJump={jumpTo}
          keyboardHint={!!onSelect}
        />

        {/* 表格在卡片内滚动：表头与分组标题吸顶，律师滚到哪都知道在看哪一组、哪一列 */}
        {/* 审核工作区：焦点在字段表里时 ↑ / ↓ 切换字段、回车编辑；表格本身可 Tab 进入 */}
        <div
          ref={scrollRef}
          tabIndex={onSelect ? 0 : undefined}
          aria-label={onSelect ? '字段列表：↑ / ↓ 切换字段，回车编辑' : undefined}
          onKeyDown={onSelect ? keyboard.onKeyDown : undefined}
          className={
            'min-h-0 flex-1 overflow-auto focus-visible:outline-none ' +
            'focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-primary/30'
          }
        >
          <table className="w-full table-fixed text-sm">
            <colgroup>
              <col className="w-[160px]" />
              <col />
              <col className="w-[180px] 2xl:w-[240px]" />
              <col className="w-[96px]" />
            </colgroup>
            <thead ref={theadRef} className="sticky top-0 z-10">
              <tr className="h-9 border-b border-border bg-muted">
                <th className="py-2.5 pl-4 pr-3 text-left text-xs font-semibold tracking-wide text-muted-foreground">
                  字段
                </th>
                <th className="px-3 py-2.5 text-left text-xs font-semibold tracking-wide text-muted-foreground">
                  值&nbsp;<span className="font-normal">(点击编辑)</span>
                </th>
                <th className="px-3 py-2.5 text-left text-xs font-semibold tracking-wide text-muted-foreground">
                  来源
                </th>
                <th className="py-2.5 pr-4 text-left text-xs font-semibold tracking-wide text-muted-foreground">
                  状态
                </th>
              </tr>
            </thead>
            {groups.map((g, gi) => (
              <tbody
                key={g.title}
                ref={(el) => { groupRefs.current[gi] = el; }}
              >
                <tr className="sticky top-9 z-[5] border-b border-border bg-secondary">
                  <th
                    colSpan={4}
                    scope="colgroup"
                    className="py-1.5 pl-4 text-left text-sm font-semibold text-secondary-foreground"
                  >
                    {g.title}
                    <span className="ml-2 font-normal text-muted-foreground">
                      {g.rows.length} 项
                      {!onlyAttention &&
                        g.rows.some(needsAttention) &&
                        `，${g.rows.filter(needsAttention).length} 项需处理`}
                    </span>
                  </th>
                </tr>
                {g.rows.map((row, idx) => (
                  <FieldRow
                    key={row.key}
                    field={row}
                    onSave={handleSave}
                    isEven={idx % 2 === 0}
                    onFeedback={onFeedback}
                    runId={runId}
                    sourcePageFiles={sourcePageFiles}
                    selected={selectedKey === row.key}
                    onSelect={onSelect}
                    ref={onSelect ? keyboard.rowRef(row.key) : undefined}
                  />
                ))}
              </tbody>
            ))}
          </table>
        </div>
      </div>
    );
  },
);
