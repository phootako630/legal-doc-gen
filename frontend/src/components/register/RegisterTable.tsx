// 起诉登记表的表格：各列可排序；超过 OVERDUE_DAYS 天没开始的整行标红，「请核对」的行给核对入口
import { ArrowDown, ArrowUp } from 'lucide-react';
import { DataTable } from '@/components/layout/DataTable';
import { Button } from '@/components/ui/button';
import { TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import type { RegisterTableModel } from '@/hooks/useRegisterTable';
import { personLines, STATUS_LABEL, type RegisterEntry } from '@/lib/register';
import { cn } from '@/lib/utils';
import { Progress, Received, StatusBadge } from './EntryCells';
import { EntryMenu, type EntryActions } from './EntryMenu';

const COLUMNS: { id: string; label: string; className?: string }[] = [
  { id: 'defendant', label: '被告', className: 'min-w-48' },
  { id: 'contract_no', label: '合同编号' },
  { id: 'received_on', label: '收到邮件' },
  { id: 'status', label: '状态' },
  { id: 'person', label: '律师' },
  { id: 'progress', label: '进展' },
  { id: 'note', label: '备注', className: 'min-w-40' },
];

const EMPTY = <span className="text-muted-foreground">—</span>;

function HeadCell({ table, id, label, className }: (typeof COLUMNS)[number] & { table: RegisterTableModel }) {
  const column = table.getColumn(id);
  const sorted = column?.getIsSorted();
  return (
    <TableHead
      className={className}
      aria-sort={sorted ? (sorted === 'asc' ? 'ascending' : 'descending') : 'none'}
    >
      <button
        type="button"
        title={`按${label}排序`}
        onClick={() => column?.toggleSorting()}
        className="flex items-center gap-1 hover:underline"
      >
        {label}
        {sorted === 'asc' && <ArrowUp className="size-3.5" />}
        {sorted === 'desc' && <ArrowDown className="size-3.5" />}
      </button>
    </TableHead>
  );
}

function PersonCell({ entry }: { entry: RegisterEntry }) {
  const person = personLines(entry);
  if (!person) return EMPTY;
  return (
    <>
      {person.name}
      <span
        className={cn('block text-xs', person.warn ? 'text-destructive' : 'text-muted-foreground')}
      >
        {person.detail}
      </span>
    </>
  );
}

interface RegisterTableProps extends EntryActions {
  table: RegisterTableModel;
  today: string;
  busy: boolean;
  /** 一条都没有时显示的内容 */
  empty: React.ReactNode;
}

export function RegisterTable({ table, today, busy, empty, onCheck, ...actions }: RegisterTableProps) {
  const rows = table.getRowModel().rows;
  return (
    <DataTable>
      <TableHeader>
        <TableRow>
          {COLUMNS.map((column) => (
            <HeadCell key={column.id} table={table} {...column} />
          ))}
          <TableHead aria-label="操作" className="sticky right-0 bg-muted" />
        </TableRow>
      </TableHeader>
      <TableBody>
        {rows.length === 0 && (
          <TableRow className="hover:bg-transparent">
            <TableCell colSpan={COLUMNS.length + 1} className="whitespace-normal">
              {empty}
            </TableCell>
          </TableRow>
        )}
        {rows.map(({ original: e }) => (
          <TableRow
            key={e.id}
            className={e.overdue ? 'bg-red-50 hover:bg-red-50' : 'bg-card hover:bg-muted'}
          >
            <TableCell className="max-w-72 whitespace-normal break-words font-medium">
              {e.defendant}
              {e.project_site && (
                <span className="block text-xs font-normal text-muted-foreground">
                  项目：{e.project_site}
                </span>
              )}
            </TableCell>
            <TableCell className="tabular-nums">{e.contract_no}</TableCell>
            <TableCell className="tabular-nums">
              <Received day={e.received_on} today={today} overdue={e.overdue} />
            </TableCell>
            <TableCell>
              <div className="flex flex-col items-start gap-1">
                <StatusBadge status={e.status} label={STATUS_LABEL[e.status]} />
                {e.status === 'check' && (
                  <Button size="xs" variant="outline" onClick={() => onCheck(e)} aria-label={`核对：${e.defendant}`}>
                    核对案件
                  </Button>
                )}
              </div>
            </TableCell>
            <TableCell><PersonCell entry={e} /></TableCell>
            <TableCell className="tabular-nums"><Progress entry={e} today={today} /></TableCell>
            <TableCell className="max-w-64 whitespace-pre-line break-words">{e.note || EMPTY}</TableCell>
            {/* 窄屏要横向滚动时，操作一直看得到 */}
            <TableCell className="sticky right-0 bg-inherit">
              <EntryMenu entry={e} today={today} busy={busy} {...actions} />
            </TableCell>
          </TableRow>
        ))}
      </TableBody>
    </DataTable>
  );
}
