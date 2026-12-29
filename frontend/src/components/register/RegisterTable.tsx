// 起诉登记表的表格：各列可排序；超过 OVERDUE_DAYS 天没开始的整行标红，「请核对」的行给核对入口，
// 同一被告另有没完成的登记的写明几件
import { ArrowDown, ArrowUp } from 'lucide-react';
import {
  ActionCell,
  ActionHead,
  DataRow,
  DataTable,
  EmptyCell,
} from '@/components/layout/DataTable';
import { Button } from '@/components/ui/button';
import { TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import type { RegisterTableModel } from '@/hooks/useRegisterTable';
import { personLines, STATUS_LABEL, type RegisterEntry } from '@/lib/register';
import type { DefendantIndex } from '@/lib/same-defendant';
import { cn } from '@/lib/utils';
import { Progress, Received, StatusBadge } from './EntryCells';
import { EntryMenu, type EntryActions } from './EntryMenu';

const COLUMNS: { id: string; label: string; className?: string }[] = [
  { id: 'defendant', label: '被告', className: 'min-w-48' },
  { id: 'contract_no', label: '合同编号' },
  { id: 'received_on', label: '收到邮件' },
  { id: 'status', label: '状态' },
  { id: 'person', label: '律师', className: 'min-w-36' },
  { id: 'progress', label: '进展' },
  { id: 'note', label: '备注', className: 'min-w-40' },
];

type HeadCellProps = (typeof COLUMNS)[number] & { table: RegisterTableModel };

function HeadCell({ table, id, label, className }: HeadCellProps) {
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
        className="flex items-center gap-1 rounded-sm outline-none hover:underline focus-visible:ring-3 focus-visible:ring-ring/50"
      >
        {label}
        {sorted === 'asc' && <ArrowUp className="size-3.5" />}
        {sorted === 'desc' && <ArrowDown className="size-3.5" />}
      </button>
    </TableHead>
  );
}

interface DefendantCellProps {
  entry: RegisterEntry;
  /** 同一被告另有几条没完成的 */
  otherCount: number;
  onOpen: () => void;
}

function DefendantCell({ entry, otherCount, onOpen }: DefendantCellProps) {
  return (
    <>
      {entry.defendant}
      {entry.project_site && (
        <span className="block text-xs font-normal text-muted-foreground">
          项目：{entry.project_site}
        </span>
      )}
      {otherCount > 0 && (
        <Button
          size="xs"
          variant="outline"
          onClick={onOpen}
          aria-label={`同一被告另有 ${otherCount} 件：${entry.defendant}`}
          className="mt-1 flex"
        >
          同一被告另有 {otherCount} 件
        </Button>
      )}
    </>
  );
}

function PersonCell({ entry, today }: { entry: RegisterEntry; today: string }) {
  const person = personLines(entry, today);
  if (!person) return <EmptyCell />;
  return (
    <>
      {person.name}
      <span
        className={cn(
          'block text-xs text-muted-foreground',
          entry.awaiting_receipt && 'text-status-review',
          person.warn && 'text-status-missing',
        )}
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
  /** 按整张表算的，不受筛选影响 */
  defendants: DefendantIndex<RegisterEntry>;
  onSameDefendant: (entry: RegisterEntry) => void;
  /** 从「同一被告的登记」跳到的那一行 */
  targetId: string | null;
  targetRef: React.Ref<HTMLTableRowElement>;
  /** 一条都没有时显示的内容 */
  empty: React.ReactNode;
}

export function RegisterTable(props: RegisterTableProps) {
  const { table, today, busy, empty, defendants, onSameDefendant, targetId, targetRef, ...rest } =
    props;
  const { onCheck, ...actions } = rest;
  const rows = table.getRowModel().rows;
  return (
    <DataTable>
      <TableHeader>
        <TableRow>
          {COLUMNS.map((column) => (
            <HeadCell
              key={column.id}
              table={table}
              {...column}
              // 没有登记时不撑开列宽，否则窄屏上空状态不在正中
              className={rows.length ? column.className : undefined}
            />
          ))}
          <ActionHead />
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
          <DataRow
            key={e.id}
            overdue={e.overdue}
            ref={e.id === targetId ? targetRef : undefined}
          >
            <TableCell className="max-w-72 whitespace-normal break-words font-medium">
              <DefendantCell
                entry={e}
                otherCount={defendants.unfinishedOthers(e).length}
                onOpen={() => onSameDefendant(e)}
              />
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
            <TableCell className="max-w-48 whitespace-normal">
              <PersonCell entry={e} today={today} />
            </TableCell>
            <TableCell className="tabular-nums"><Progress entry={e} today={today} /></TableCell>
            <TableCell className="max-w-64 whitespace-pre-line break-words">{e.note || <EmptyCell />}</TableCell>
            <ActionCell>
              <EntryMenu entry={e} today={today} busy={busy} {...actions} />
            </ActionCell>
          </DataRow>
        ))}
      </TableBody>
    </DataTable>
  );
}
