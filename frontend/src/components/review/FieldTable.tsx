// 字段审核表格：管理 ReviewField[] 状态，按组渲染 FieldRow；工具栏（计数、分组跳转、「只看需处理的」）+ 卡片内滚动、表头与分组标题吸顶
import { useState, useCallback, useEffect, useRef } from 'react';
import { FieldRow } from './FieldRow';
import { FieldTableToolbar } from './FieldTableToolbar';
import { buildEditedRows, collectEdits, withValidations } from '@/lib/build-review-fields';
import { attentionView, groupReviewFields, keepAttention, needsAttention } from '@/lib/field-groups';
import { useFieldKeyboard } from '@/hooks/useFieldKeyboard';
import type { SelectVia } from '@/lib/material-view-report';
import type { ExtractedFields, FieldStatus, ReviewField, ValidationCheck } from '@/lib/types';

interface FieldTableProps {
  /** 分析结果里的字段 */
  extractedFields: ExtractedFields;
  /** 当前显示的字段：系统按律师的修改重新推出的已换进来（#422）；没有修改时与 extractedFields 相同 */
  currentFields: ExtractedFields;
  /** 分析时的校验结论：只用来定各行的初始状态。切换页面回来重新挂载时，当前结论已是重算过的，不能代替它 */
  analyzedValidations: ValidationCheck[];
  /** 当前校验结论：律师改字段后重算的（#216），冲突标记随之刷新 */
  validations?: ValidationCheck[];
  /** 最近一次重算失败：表里的值与状态可能不是最新 */
  stale?: boolean;
  /** 行内「反馈」按钮回调；不传则不显示 */
  onFeedback?: (field: ReviewField) => void;
  /** 之前已做的修改（字段 key → 值）：从预览页返回时恢复 */
  initialEdits?: Record<string, string>;
  /** 每次修改后回报全部修改，由流程状态保存 */
  onEditsChange?: (edits: Record<string, string>) => void;
  /** 律师改过、补充材料后系统给出别的值的几栏（字段 key → 新值，#598）：给「改用新值」 */
  newValues?: Record<string, string>;
  /** 审核工作区（#246）：当前选中的字段 */
  selectedKey: string | null;
  /** 从「需处理」清单点来的字段：滚到这一行。每点一次给一个新对象，同一字段再点一次也照样滚 */
  jump?: { key: string } | null;
  /** 审核工作区（#246）：律师点某行（via 省略）或用 ↑ / ↓ 切换（via 为 keyboard，#258）时选中该字段 */
  onSelect: (key: string, via?: SelectVia) => void;
  /** 来源页码下的补充说明：拆分过的合并文件注明原页码（lib/merged-page）；没有时返回 null */
  pageNote?: (field: ReviewField) => string | null;
}

export function FieldTable({
  extractedFields,
  currentFields,
  analyzedValidations,
  validations = [],
  stale = false,
  onFeedback,
  initialEdits,
  onEditsChange,
  newValues = {},
  selectedKey,
  jump = null,
  onSelect,
  pageNote,
}: FieldTableProps) {
  const [rows, setRows] = useState<ReviewField[]>(() =>
    buildEditedRows(extractedFields, analyzedValidations, initialEdits ?? {}),
  );
  // 「只看需处理的」据此保留行（见 keepAttention）
  const [keptStatus, setKeptStatus] = useState<ReadonlyMap<string, FieldStatus>>(
    () => new Map(rows.map((r) => [r.key, r.status])),
  );

  // value 为 undefined 是不要律师的修改了，改用系统的值（「改用新值」）
  const handleSave = useCallback(
    (key: string, value: string | undefined) => {
      const next = rows.map((r) => (r.key === key ? { ...r, editedValue: value } : r));
      setRows(next);
      onEditsChange?.(collectEdits(next));
    },
    [rows, onEditsChange],
  );

  // 各行按重新推出的字段与当前校验结论刷新；律师改过的行也换来源和页码，只是保留改后的值。
  // rows 里留着分析时的，撤销修改后照旧显示
  const shown = withValidations(rows, currentFields, validations);
  const kept = keepAttention(keptStatus, shown);
  if (kept !== keptStatus) setKeptStatus(kept);
  const counts = shown.reduce(
    (acc, r) => { acc[r.status] = (acc[r.status] ?? 0) + 1; return acc; },
    {} as Record<string, number>,
  );
  // 只看缺失 / 冲突 / 待核实的字段（规则见 attentionView）
  const [onlyAttention, setOnlyAttention] = useState(false);
  const attention = attentionView(shown, keptStatus, onlyAttention);
  const groups = groupReviewFields(attention.listed);
  // 键盘逐项核对（#258）：按显示顺序在列出的字段间切换，不显示的字段不会被选中
  const keyboard = useFieldKeyboard(
    groups.flatMap((g) => g.rows.map((r) => r.key)),
    selectedKey,
    onSelect,
  );

  const { focusRow } = keyboard;
  useEffect(() => {
    if (jump) focusRow(jump.key);
  }, [jump, focusRow]);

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
        stale={stale}
      />

      {/* 表格在卡片内滚动：表头与分组标题吸顶，律师滚到哪都知道在看哪一组、哪一列 */}
      {/* 审核工作区：焦点在字段表里时 ↑ / ↓ 切换字段、回车编辑；表格本身可 Tab 进入 */}
      <div
        ref={scrollRef}
        tabIndex={0}
        aria-label="案件信息：↑ / ↓ 切换，回车编辑"
        onKeyDown={keyboard.onKeyDown}
        className={
          'min-h-0 flex-1 overflow-auto focus-visible:outline-none ' +
          'focus-visible:ring-3 focus-visible:ring-inset focus-visible:ring-ring/50'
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
              <th className="py-0 pl-4 pr-3 text-left text-xs font-semibold tracking-wide text-muted-foreground">
                信息
              </th>
              <th className="px-3 py-0 text-left text-xs font-semibold tracking-wide text-muted-foreground">
                内容&nbsp;<span className="font-normal">(点击编辑)</span>
              </th>
              <th className="px-3 py-0 text-left text-xs font-semibold tracking-wide text-muted-foreground">
                来源
              </th>
              <th className="py-0 pr-4 text-left text-xs font-semibold tracking-wide text-muted-foreground">
                状态
              </th>
            </tr>
          </thead>
          {groups.map((g, gi) => (
            <tbody
              key={g.title}
              ref={(el) => { groupRefs.current[gi] = el; }}
            >
              {/* 表头高 36px，这里吸在 35px：叠 1px，滚动时行里的字不会从两条之间漏出来 */}
              <tr className="sticky top-8.75 z-[5] border-b border-border bg-secondary">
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
                  newValue={newValues[row.key]}
                  isEven={idx % 2 === 0}
                  onFeedback={onFeedback}
                  selected={selectedKey === row.key}
                  onSelect={onSelect}
                  pageNote={pageNote?.(row)}
                  ref={keyboard.rowRef(row.key)}
                />
              ))}
            </tbody>
          ))}
        </table>
      </div>
    </div>
  );
}
