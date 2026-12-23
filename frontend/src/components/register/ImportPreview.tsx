// 导入 Excel 后的比对结果：新增、内容不同、要管理员选的（编号登记过但日期不同，或同一天登记过几条）逐行列出，
// 管理员确认后才保存；不删除已有登记
import { useState } from 'react';
import { Check, Loader2, X } from 'lucide-react';
import { Button } from '@/components/ui/button';
import {
  chosenTarget,
  defaultChoice,
  importItems,
  targetLabel,
  type ImportChoice,
  type ImportItem,
  type ImportPreview as Preview,
  type ImportRow,
} from '@/lib/register';

interface ImportPreviewProps {
  preview: Preview;
  saving: boolean;
  onConfirm: (items: ImportItem[]) => void;
  onCancel: () => void;
}

const KIND: Record<'add' | 'update' | 'choose' | 'error', { label: string; className: string }> = {
  add: { label: '新增', className: 'bg-emerald-50 text-emerald-700 border-emerald-200' },
  update: { label: '内容不同', className: 'bg-amber-50 text-amber-800 border-amber-200' },
  choose: { label: '编号已登记过', className: 'bg-amber-50 text-amber-800 border-amber-200' },
  error: { label: '不能导入', className: 'bg-red-50 text-red-700 border-red-200' },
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
    <select
      aria-label={`第 ${row.row} 行怎么处理`}
      value={optionOf(choice)}
      onChange={(e) => onChange(choiceOf(e.target.value))}
      className="h-8 shrink-0 rounded-lg border border-input bg-background px-2 text-sm"
    >
      {row.kind === 'choose' && <option value="">请选择</option>}
      {row.can_add && <option value="add">新增一条</option>}
      {row.targets.map((t) => (
        <option key={t.entry_id} value={t.entry_id}>
          {targetLabel(t, row.targets)}
        </option>
      ))}
      <option value="skip">不导入</option>
    </select>
  );
}

function RowDetail({ row, choice }: { row: ImportRow; choice: ImportChoice }) {
  const target = chosenTarget(row, choice);
  return (
    <div className="min-w-0 flex-1">
      <p className="break-words font-medium">
        <span className="mr-2 font-normal text-muted-foreground">第 {row.row} 行</span>
        {row.values ? `${row.values.defendant}（${row.values.contract_no}）` : row.message}
      </p>
      {row.values && <p className="text-xs text-muted-foreground">{row.values.received_on} 收到</p>}
      {target?.changes.map((c) => (
        <p key={c.label} className="mt-1 break-words text-muted-foreground">
          {c.label}：<span className="line-through">{c.old || '（空）'}</span>
          {' → '}
          <span className="font-medium text-foreground">{c.new || '（空）'}</span>
        </p>
      ))}
    </div>
  );
}

export function ImportPreview({ preview, saving, onConfirm, onCancel }: ImportPreviewProps) {
  const [choices, setChoices] = useState(
    () => new Map(preview.rows.map((r) => [r.row, defaultChoice(r)])),
  );
  const shown = preview.rows.filter((r) => r.kind !== 'same');
  const same = preview.rows.length - shown.length;
  const undecided = shown.filter((r) => r.kind === 'choose' && !choices.get(r.row)).length;
  const items = importItems(preview.rows, choices);
  const updates = items.filter((i) => i.entry_id).length;

  return (
    <div className="space-y-3 rounded-lg border border-border bg-muted/30 p-4 text-sm">
      <p className="font-medium">
        《{preview.source_file}》：将新增 {items.length - updates} 条、更新 {updates} 条
        {same > 0 && `，${same} 条与已有登记相同，不用处理`}
      </p>
      <p className="text-xs text-muted-foreground">
        还没有保存。表格里没有的登记不会删除；「状态」「经办律师」等系统填的列不会导入。
      </p>
      {shown.length > 0 && (
        <ul className="max-h-96 divide-y divide-border overflow-y-auto rounded-md border border-border bg-background">
          {shown.map((row) => {
            const kind = KIND[row.kind as keyof typeof KIND];
            return (
              <li key={row.row} className="flex items-start gap-3 px-3 py-2">
                <span className={`mt-0.5 shrink-0 rounded border px-1.5 py-0.5 text-xs ${kind.className}`}>
                  {kind.label}
                </span>
                <RowDetail row={row} choice={choices.get(row.row) ?? null} />
                {row.kind !== 'error' && (
                  <ChoiceSelect
                    row={row}
                    choice={choices.get(row.row) ?? null}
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
          <span className="text-destructive">还有 {undecided} 行请选择怎么处理</span>
        )}
        <Button variant="outline" onClick={onCancel} disabled={saving} className="gap-1.5">
          <X className="h-4 w-4" />
          取消
        </Button>
        <Button
          onClick={() => onConfirm(items)}
          disabled={saving || undecided > 0 || items.length === 0}
          className="gap-1.5"
        >
          {saving ? <Loader2 className="h-4 w-4 animate-spin" /> : <Check className="h-4 w-4" />}
          确认导入
        </Button>
      </div>
    </div>
  );
}
