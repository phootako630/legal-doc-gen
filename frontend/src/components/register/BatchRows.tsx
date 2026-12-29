// 批量登记弹窗里的各条：编号、被告、收到日期、指派律师都能逐条改；没填的、编号重复的就在那一格里说明
import { X } from 'lucide-react';
import { ActionCell, ActionHead, DataRow, DataTable } from '@/components/layout/DataTable';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import type { Lawyer } from '@/lib/register';
import type { BatchRow, Repeat, RowIssues } from '@/lib/register-batch';
import { AssigneeSelect } from './AssigneeSelect';
import { DatePicker } from './DatePicker';

interface BatchRowsProps {
  rows: BatchRow[];
  /** 与 rows 一一对应 */
  issues: RowIssues[];
  /** 「同一被告」的提示，与 rows 一一对应 */
  sameDefendant: (string | null)[];
  lawyers: Lawyer[];
  today: string;
  onChange: (key: number, change: Partial<BatchRow>) => void;
  onCheckAll: (checked: boolean) => void;
  onRemove: (key: number) => void;
}

const CHECKBOX = 'block size-4 accent-primary';

function NumberCell({ row, n, repeat, noNumber, onChange }: {
  row: BatchRow;
  n: number;
  repeat: Repeat | null;
  noNumber: boolean;
  onChange: (change: Partial<BatchRow>) => void;
}) {
  return (
    <TableCell className="space-y-1 whitespace-normal align-top">
      <Input
        aria-label={`第 ${n} 条的合同编号`}
        aria-invalid={noNumber}
        placeholder="请填写"
        value={row.contract_no}
        onChange={(e) => onChange({ contract_no: e.target.value })}
        className="h-9 bg-card"
      />
      {repeat && (
        <div className="text-xs">
          <p className={repeat.confirmed ? 'text-muted-foreground' : 'text-status-review'}>
            {repeat.text}
          </p>
          <label className="mt-0.5 flex cursor-pointer items-center gap-1.5">
            <input
              type="checkbox"
              checked={repeat.confirmed}
              onChange={(e) => onChange({ confirmedDuplicates: e.target.checked ? repeat.found : null })}
              className="size-3.5 accent-primary"
            />
            再次要求起诉，仍然登记
          </label>
        </div>
      )}
    </TableCell>
  );
}

function DefendantCell({ row, n, hint, noDefendant, onChange }: {
  row: BatchRow;
  n: number;
  hint: string | null;
  noDefendant: boolean;
  onChange: (change: Partial<BatchRow>) => void;
}) {
  const hintId = `batch-row-same-${row.key}`;
  return (
    <TableCell className="space-y-1 whitespace-normal align-top">
      <Input
        aria-label={`第 ${n} 条的被告名称`}
        aria-invalid={noDefendant}
        aria-describedby={hint ? hintId : undefined}
        placeholder="请填写"
        value={row.defendant}
        onChange={(e) => onChange({ defendant: e.target.value })}
        className="h-9 bg-card"
      />
      {row.file && <p className="text-xs break-all text-muted-foreground">{row.file.name}</p>}
      {hint && <p id={hintId} className="text-xs text-status-review">{hint}</p>}
    </TableCell>
  );
}

function AssigneeCell({ row, n, inactive, lawyers, onChange }: {
  row: BatchRow;
  n: number;
  inactive: boolean;
  lawyers: Lawyer[];
  onChange: (change: Partial<BatchRow>) => void;
}) {
  const none = { value: '', label: '不指派' };
  const stopped = { value: row.assignee ?? '', label: '账号已停用，请重新选择' };
  return (
    <TableCell className="align-top">
      <AssigneeSelect
        label={`第 ${n} 条的指派律师`}
        value={row.assignee ?? ''}
        lawyers={lawyers}
        others={inactive ? [stopped, none] : [none]}
        onChange={(username) => onChange({ assignee: username || null })}
        className={inactive ? 'h-9 w-full border-destructive' : 'h-9 w-full'}
      />
    </TableCell>
  );
}

export function BatchRows(props: BatchRowsProps) {
  const { rows, issues, sameDefendant, lawyers, today, onChange, onCheckAll, onRemove } = props;
  return (
    <DataTable className="min-w-4xl table-fixed">
      <TableHeader>
        <TableRow>
          <TableHead className="w-12">
            <input
              type="checkbox"
              aria-label="全部勾选"
              checked={rows.every((r) => r.checked)}
              onChange={(e) => onCheckAll(e.target.checked)}
              className={CHECKBOX}
            />
          </TableHead>
          <TableHead className="w-10">序号</TableHead>
          <TableHead className="w-52">合同编号</TableHead>
          <TableHead>被告名称</TableHead>
          <TableHead className="w-44">收到邮件日期</TableHead>
          <TableHead className="w-40">指派律师</TableHead>
          <ActionHead className="w-14" />
        </TableRow>
      </TableHeader>
      <TableBody>
        {rows.map((row, i) => {
          const n = i + 1;
          const change = (c: Partial<BatchRow>) => onChange(row.key, c);
          return (
            <DataRow key={row.key}>
              <TableCell className="align-top">
                <label className="flex h-9 cursor-pointer items-center">
                  <input
                    type="checkbox"
                    aria-label={`勾选第 ${n} 条`}
                    checked={row.checked}
                    onChange={(e) => change({ checked: e.target.checked })}
                    className={CHECKBOX}
                  />
                </label>
              </TableCell>
              <TableCell className="align-top">
                <span className="flex h-9 items-center tabular-nums">{n}</span>
              </TableCell>
              <NumberCell
                row={row}
                n={n}
                repeat={issues[i].repeat}
                noNumber={issues[i].noNumber}
                onChange={change}
              />
              <DefendantCell
                row={row}
                n={n}
                hint={sameDefendant[i]}
                noDefendant={issues[i].noDefendant}
                onChange={change}
              />
              <TableCell className="align-top">
                <span id={`batch-row-day-${row.key}`} className="sr-only">
                  第 {n} 条的收到邮件日期
                </span>
                <DatePicker
                  labelledBy={`batch-row-day-${row.key}`}
                  value={row.received_on}
                  today={today}
                  onChange={(received_on) => change({ received_on })}
                />
              </TableCell>
              <AssigneeCell
                row={row}
                n={n}
                inactive={issues[i].inactive}
                lawyers={lawyers}
                onChange={change}
              />
              <ActionCell className="align-top">
                <Button
                  type="button"
                  variant="ghost"
                  size="icon"
                  title="移除"
                  aria-label={`移除第 ${n} 条`}
                  onClick={() => onRemove(row.key)}
                >
                  <X />
                </Button>
              </ActionCell>
            </DataRow>
          );
        })}
      </TableBody>
    </DataTable>
  );
}
