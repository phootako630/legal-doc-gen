// 起诉登记表的筛选与排序状态：默认只看当月收到的、最近的在前；切换月份、看以前没完成的都是改「收到邮件日期」等筛选条件
import { useState } from 'react';
import { useTable, type ColumnFiltersState, type SortingState } from '@tanstack/react-table';
import {
  beforeThisMonth,
  monthOf,
  monthRange,
  needsReassign,
  UNFINISHED,
  type DateRange,
  type Register,
} from '@/lib/register';
import { defaultFilters, registerColumns, registerFeatures } from '@/lib/register-table';

export function useRegisterTable({ entries, today }: Register) {
  const [columnFilters, setFilters] = useState<ColumnFiltersState>(() => defaultFilters(today));
  const [sorting, setSorting] = useState<SortingState>([{ id: 'received_on', desc: true }]);
  const table = useTable({
    features: registerFeatures,
    columns: registerColumns,
    data: entries,
    getRowId: (e) => e.id,
    state: { columnFilters, sorting },
    onColumnFiltersChange: setFilters,
    onSortingChange: setSorting,
  });

  const received = columnFilters.find((f) => f.id === 'received_on')?.value;
  const month = monthOf(received as DateRange | undefined);
  /** 换月份，其他筛选条件不变；空串为不限 */
  const setMonth = (next: string) =>
    table.getColumn('received_on')?.setFilterValue(next ? monthRange(next) : undefined);
  const showAll = () => setFilters([]);
  const showEarlier = () =>
    setFilters([
      { id: 'received_on', value: beforeThisMonth(today) },
      { id: 'status', value: UNFINISHED },
    ]);
  /** 指派给了已停用账号、还没完成的：不限月份 */
  const showReassign = () => {
    const usernames = needsReassign(entries).flatMap((e) => e.assignee?.username ?? []);
    setFilters([
      { id: 'status', value: UNFINISHED },
      { id: 'assignee', value: [...new Set(usernames)] },
    ]);
  };
  const showCurrentMonth = () => setFilters(defaultFilters(today));

  return {
    table,
    month,
    filterCount: columnFilters.length,
    setMonth,
    showAll,
    showEarlier,
    showReassign,
    showCurrentMonth,
  };
}

export type RegisterTableModel = ReturnType<typeof useRegisterTable>['table'];
