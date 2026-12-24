// 起诉登记表的表格：各列可排序、可筛选；超过 OVERDUE_DAYS 天没开始的整行标红，「请核对」的行给核对入口
import { ArrowDown, ArrowUp } from 'lucide-react';
import { Button } from '@/components/ui/button';
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table';
import type { RegisterTableModel } from '@/hooks/useRegisterTable';
import {
  assigneeName,
  formatDateTime,
  STATUS_LABEL,
  STATUS_ORDER,
  type DateRange,
  type RegisterEntry,
} from '@/lib/register';
import type { peopleOptions } from '@/lib/register-table';
import { OverdueDays, StatusBadge, When } from './EntryCells';
import { EntryMenu, type EntryActions } from './EntryMenu';
import { FilterPopover, type FilterKind } from './FilterPopover';

const COLUMNS: { id: string; label: string; kind: FilterKind; className?: string }[] = [
  { id: 'defendant', label: '被告名称', kind: 'text', className: 'min-w-48 pl-4' },
  { id: 'contract_no', label: '合同编号', kind: 'text' },
  { id: 'received_on', label: '收到邮件日期', kind: 'date' },
  { id: 'status', label: '状态', kind: 'set' },
  { id: 'assignee', label: '指派律师', kind: 'set' },
  { id: 'lawyer', label: '经办律师', kind: 'set' },
  { id: 'started_at', label: '开始时间', kind: 'date' },
  { id: 'generated_at', label: '生成时间', kind: 'date' },
  { id: 'note', label: '备注', kind: 'text', className: 'min-w-32' },
];

interface ColumnFilterProps {
  column: NonNullable<ReturnType<RegisterTableModel['getColumn']>>;
  label: string;
  kind: FilterKind;
  options: { value: string; label: string }[];
}

/** 表格库不记各列筛选条件的类型：在这里按列的筛选方式定下来，与 register-table.ts 各列的 filterFn 对应 */
function ColumnFilter({ column, label, kind, options }: ColumnFilterProps) {
  const value = column.getFilterValue();
  const onChange = (next: string | string[] | DateRange | undefined) => column.setFilterValue(next);
  const shared = { label, onChange };
  if (kind === 'text')
    return <FilterPopover {...shared} kind={kind} value={value as string | undefined} />;
  if (kind === 'date')
    return <FilterPopover {...shared} kind={kind} value={value as DateRange | undefined} />;
  return (
    <FilterPopover
      {...shared}
      kind={kind}
      value={value as string[] | undefined}
      options={options}
    />
  );
}

const STATUS_OPTIONS = STATUS_ORDER.map((s) => ({ value: s, label: STATUS_LABEL[s] }));

function StatusCell({ entry, today, onCheck }: {
  entry: RegisterEntry;
  today: string;
  onCheck: () => void;
}) {
  return (
    <div className="flex flex-col items-start gap-1">
      <StatusBadge status={entry.status} label={STATUS_LABEL[entry.status]} />
      {entry.overdue && <OverdueDays receivedOn={entry.received_on} today={today} />}
      {entry.status === 'check' && (
        <Button size="xs" variant="outline" onClick={onCheck} aria-label={`核对：${entry.defendant}`}>
          核对案件
        </Button>
      )}
    </div>
  );
}

interface RegisterTableProps extends EntryActions {
  table: RegisterTableModel;
  /** 指派律师、经办律师的筛选选项 */
  people: ReturnType<typeof peopleOptions>;
  today: string;
  busy: boolean;
}

export function RegisterTable({ table, people, today, busy, ...actions }: RegisterTableProps) {
  const rows = table.getRowModel().rows;
  const options: Record<string, { value: string; label: string }[]> = {
    status: STATUS_OPTIONS,
    ...people,
  };
  return (
    <div className="overflow-hidden rounded-lg border border-border">
      <Table>
        <TableHeader className="bg-muted/60">
          <TableRow>
            {COLUMNS.map(({ id, label, kind, className }) => {
              const column = table.getColumn(id);
              if (!column) return null;
              const sorted = column.getIsSorted();
              return (
                <TableHead
                  key={id}
                  className={className}
                  aria-sort={sorted ? (sorted === 'asc' ? 'ascending' : 'descending') : 'none'}
                >
                  <span className="flex items-center gap-0.5">
                    <button
                      type="button"
                      title={`按${label}排序`}
                      onClick={() => column.toggleSorting()}
                      className="flex items-center gap-1 font-medium hover:underline"
                    >
                      {label}
                      {sorted === 'asc' && <ArrowUp className="h-3.5 w-3.5" />}
                      {sorted === 'desc' && <ArrowDown className="h-3.5 w-3.5" />}
                    </button>
                    <ColumnFilter
                      column={column}
                      label={label}
                      kind={kind}
                      options={options[id] ?? []}
                    />
                  </span>
                </TableHead>
              );
            })}
            <TableHead>最后修改</TableHead>
            <TableHead aria-label="操作" className="sticky right-0 bg-muted" />
          </TableRow>
        </TableHeader>
        <TableBody>
          {rows.length === 0 && (
            <TableRow>
              <TableCell
                colSpan={COLUMNS.length + 2}
                className="py-10 text-center text-muted-foreground"
              >
                没有符合条件的登记
              </TableCell>
            </TableRow>
          )}
          {rows.map(({ original: e }) => (
            <TableRow
              key={e.id}
              className={e.overdue ? 'bg-red-50 hover:bg-red-50' : 'bg-card hover:bg-muted'}
            >
              <TableCell className="max-w-72 whitespace-normal break-words pl-4 font-medium">
                {e.defendant}
                {e.project_site && (
                  <span className="mt-0.5 block text-xs font-normal text-muted-foreground">
                    项目：{e.project_site}
                  </span>
                )}
              </TableCell>
              <TableCell className="tabular-nums">{e.contract_no}</TableCell>
              <TableCell className="tabular-nums">{e.received_on}</TableCell>
              <TableCell>
                <StatusCell entry={e} today={today} onCheck={() => actions.onCheck(e)} />
              </TableCell>
              <TableCell className={e.assignee?.active === false ? 'text-destructive' : undefined}>
                {e.assignee ? (
                  assigneeName(e.assignee)
                ) : (
                  <span className="text-muted-foreground">—</span>
                )}
              </TableCell>
              <TableCell>{e.lawyer ?? <span className="text-muted-foreground">—</span>}</TableCell>
              <TableCell className="tabular-nums"><When seconds={e.started_at} /></TableCell>
              <TableCell className="tabular-nums"><When seconds={e.generated_at} /></TableCell>
              <TableCell className="max-w-56 whitespace-pre-line break-words">{e.note}</TableCell>
              <TableCell className="text-xs text-muted-foreground">
                {e.updated_by ?? '—'}
                <span className="block tabular-nums">{formatDateTime(e.updated_at)}</span>
              </TableCell>
              {/* 窄屏要横向滚动时，操作一直看得到 */}
              <TableCell className="sticky right-0 bg-inherit pr-4">
                <EntryMenu entry={e} busy={busy} {...actions} />
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  );
}
