// 起诉登记表的筛选与排序状态：默认只看当月收到的、最近的在前；换月份时其他筛选条件不变
import { useMemo, useState } from 'react';
import { useTable, type SortingState } from '@tanstack/react-table';
import type { Register, RegisterEntry } from '@/lib/register';
import {
  ANYONE,
  applyFilters,
  defaultFilters,
  filtersToShow,
  type Period,
  type RegisterFilters,
} from '@/lib/register-filter';
import { registerColumns, registerFeatures } from '@/lib/register-table';

export function useRegisterTable({ entries, today }: Register) {
  const [filters, setFilters] = useState(() => defaultFilters(today));
  const [sorting, setSorting] = useState<SortingState>([{ id: 'received_on', desc: true }]);
  // 表格库按 data 的引用判断要不要重算，所以筛选结果要缓存
  const { shown, tabs } = useMemo(
    () => applyFilters(entries, filters, today),
    [entries, filters, today],
  );
  const table = useTable({
    features: registerFeatures,
    columns: registerColumns,
    data: shown,
    getRowId: (e) => e.id,
    state: { sorting },
    onSortingChange: setSorting,
  });

  const change = (next: Partial<RegisterFilters>) => setFilters((f) => ({ ...f, ...next }));
  /** 从提醒点进来：条件全部换掉，否则原来的筛选会让件数和提醒里写的对不上 */
  const showOnly = (period: Period) => setFilters({ ...defaultFilters(today), period });
  /** 让这一条出现在表格里 */
  const reveal = (entry: RegisterEntry) =>
    setFilters((f) => filtersToShow(entry, entries, f, today));
  const clear = () => change({ tab: 'all', query: '', person: ANYONE });

  return { table, tabs, filters, change, showOnly, reveal, clear };
}

export type RegisterTableModel = ReturnType<typeof useRegisterTable>['table'];
