// 导入 Excel 后的比对结果：新增、内容不同、要管理员选的（编号登记过但日期不同，或同一天登记过几条；律师对不上账号）逐行列出，
// 管理员确认后才保存；不删除已有登记
import { useState } from 'react';
import { Check, Loader2, X } from 'lucide-react';
import { NativeSelect } from '@/components/layout/NativeSelect';
import { Button } from '@/components/ui/button';
import { Card, CardContent } from '@/components/ui/card';
import {
  assigneeUndecided,
  chosenTarget,
  defaultChoice,
  importItems,
  KEEP_ASSIGNEE,
  newAssigneeText,
  targetLabel,
  undecidedRows,
  type AssigneeChoices,
  type ImportChoice,
  type ImportItem,
  type ImportPreview as Preview,
  type ImportRow,
  type Lawyer,
} from '@/lib/register';
import { shortDay } from '@/lib/short-time';
import { AssigneeSelect } from './AssigneeSelect';

interface ImportPreviewProps {
  preview: Preview;
  /** 可以指派的律师 */
  lawyers: Lawyer[];
  saving: boolean;
  onConfirm: (items: ImportItem[]) => void;
  onCancel: () => void;
}

const KIND: Record<'add' | 'update' | 'choose' | 'error', { label: string; className: string }> = {
  // 新增是正常情况，只写普通文字；透明边框让它与下面几种对齐
  add: { label: '新增', className: 'border-transparent text-muted-foreground' },
  update: { label: '内容不同', className: 'bg-status-review-bg text-status-review border-status-review-border' },
  choose: { label: '编号已登记过', className: 'bg-status-review-bg text-status-review border-status-review-border' },
  error: { label: '不能导入', className: 'bg-status-missing-bg text-status-missing border-status-missing-border' },
};

/** 下拉框的选项值：登记编号是 32 位十六进制，不会与 add、skip 相同 */
const optionOf = (choice: ImportChoice): string =>
  choice?.kind === 'update' ? choice.entryId : (choice?.kind ?? '');
const choiceOf = (option: string): ImportChoice => {
  if (!option) return null;
  return option === 'add' || option === 'skip'
    ? { kind: option }
    : { kind: 'update', entryId: option };
};

function ChoiceSelect({ row, choice, onChange }: {
  row: ImportRow;
  choice: ImportChoice;
  onChange: (choice: ImportChoice) => void;
}) {
  return (
    <NativeSelect
      aria-label={`第 ${row.row} 行怎么处理`}
      value={optionOf(choice)}
      onChange={(e) => onChange(choiceOf(e.target.value))}
      className="shrink-0"
    >
      {row.kind === 'choose' && <option value="">请选择</option>}
      {row.can_add && <option value="add">新增一条</option>}
      {row.targets.map((t) => (
        <option key={t.entry_id} value={t.entry_id}>
          {targetLabel(t, row.targets)}
        </option>
      ))}
      <option value="skip">不导入</option>
    </NativeSelect>
  );
}

/** 表格里写的律师对不上账号：由管理员选，不猜 */
function AssigneePicker({ row, choice, lawyers, picked, undecided, onPick }: {
  row: ImportRow;
  choice: ImportChoice;
  lawyers: Lawyer[];
  picked: string | undefined;
  undecided: boolean;
  onPick: (value: string) => void;
}) {
  if (!row.assignee_text || !choice || choice.kind === 'skip') return null;
  const keep = choice.kind === 'update' ? '保持原来的指派' : '不指派';
  const others = [{ value: KEEP_ASSIGNEE, label: keep }];
  return (
    <div className="mt-1 flex flex-wrap items-center gap-2">
      <span className={undecided ? 'text-destructive' : 'text-muted-foreground'}>
        指派律师「{row.assignee_text}」对不上账号（没有、同名或已停用），请选择
      </span>
      <AssigneeSelect
        label={`第 ${row.row} 行指派给谁`}
        value={picked ?? ''}
        lawyers={lawyers}
        others={undecided ? [{ value: '', label: '请选择' }, ...others] : others}
        onChange={(value) => value && onPick(value)}
      />
    </div>
  );
}

function RowDetail({ row, choice, lawyers, children }: {
  row: ImportRow;
  choice: ImportChoice;
  lawyers: Lawyer[];
  children: React.ReactNode;
}) {
  const target = chosenTarget(row, choice);
  const assignee = newAssigneeText(row, choice, lawyers);
  return (
    <div className="min-w-0 flex-1">
      <p className="break-words font-medium">
        <span className="mr-2 font-normal text-muted-foreground">第 {row.row} 行</span>
        {row.values ? `${row.values.defendant}（${row.values.contract_no}）` : row.message}
      </p>
      {row.values && <p className="text-xs text-muted-foreground">{shortDay(row.values.received_on)}收到</p>}
      {assignee && (
        <p className="mt-1 break-words text-muted-foreground">
          指派律师：<span className="font-medium text-foreground">{assignee}</span>
        </p>
      )}
      {target?.changes.map((c) => (
        <p key={c.label} className="mt-1 break-words text-muted-foreground">
          {c.label}：<span className="line-through">{c.old || '（空）'}</span>
          {' → '}
          <span className="font-medium text-foreground">{c.new || '（空）'}</span>
        </p>
      ))}
      {children}
    </div>
  );
}

export function ImportPreview({ preview, lawyers, saving, onConfirm, onCancel }: ImportPreviewProps) {
  const [choices, setChoices] = useState(
    () => new Map(preview.rows.map((r) => [r.row, defaultChoice(r)])),
  );
  const [assignees, setAssignees] = useState<AssigneeChoices>(new Map());
  const shown = preview.rows.filter((r) => r.kind !== 'same');
  const same = preview.rows.length - shown.length;
  const undecided = undecidedRows(shown, choices, assignees);
  const items = importItems(preview.rows, choices, assignees);
  const updates = items.filter((i) => i.entry_id).length;

  return (
    <Card>
      <CardContent className="space-y-3">
        <p className="font-medium">
          《{preview.source_file}》：将新增 {items.length - updates} 条、更新 {updates} 条
          {same > 0 && `，${same} 条与已有登记相同，不用处理`}
        </p>
        <p className="text-xs text-muted-foreground">
          还没有保存。表格里没有的登记不会删除；「状态」「经办律师」等系统填的列不会导入。「指派律师」填姓名，留空的不改动已有的指派。
        </p>
        {shown.length > 0 && (
          <ul className="max-h-96 divide-y divide-border overflow-y-auto rounded-lg border border-border bg-card">
            {shown.map((row) => {
              const kind = KIND[row.kind as keyof typeof KIND];
              const choice = choices.get(row.row) ?? null;
              return (
                <li key={row.row} className="flex items-start gap-3 px-3 py-2">
                  <span className={`mt-0.5 shrink-0 rounded-sm border px-1.5 py-0.5 text-xs ${kind.className}`}>
                    {kind.label}
                  </span>
                  <RowDetail row={row} choice={choice} lawyers={lawyers}>
                    <AssigneePicker
                      row={row}
                      choice={choice}
                      lawyers={lawyers}
                      picked={assignees.get(row.row)}
                      undecided={assigneeUndecided(row, choice, assignees)}
                      onPick={(value) => setAssignees(new Map(assignees).set(row.row, value))}
                    />
                  </RowDetail>
                  {row.kind !== 'error' && (
                    <ChoiceSelect
                      row={row}
                      choice={choice}
                      onChange={(c) => setChoices(new Map(choices).set(row.row, c))}
                    />
                  )}
                </li>
              );
            })}
          </ul>
        )}
        <div className="flex items-center justify-end gap-2">
          {undecided > 0 && (
            <span className="text-destructive">还有 {undecided} 行请选择</span>
          )}
          <Button variant="outline" onClick={onCancel} disabled={saving}>
            <X />
            取消
          </Button>
          <Button
            onClick={() => onConfirm(items)}
            disabled={saving || undecided > 0 || items.length === 0}
          >
            {saving ? <Loader2 className="animate-spin" /> : <Check />}
            确认导入
          </Button>
        </div>
      </CardContent>
    </Card>
  );
}
