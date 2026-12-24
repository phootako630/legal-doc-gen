// 起诉登记表各列的筛选与排序（TanStack Table）：被告、合同编号、备注按文字，日期按范围，状态、经办律师可选多个
import {
  columnFilteringFeature,
  createColumnHelper,
  createFilteredRowModel,
  createSortedRowModel,
  rowSortingFeature,
  tableFeatures,
  type ColumnFiltersState,
  type Row,
} from '@tanstack/react-table';
import {
  dayOf,
  inRange,
  monthRange,
  STATUS_ORDER,
  textMatches,
  type DateRange,
  type RegisterEntry,
} from './register';

export const registerFeatures = tableFeatures({
  columnFilteringFeature,
  rowSortingFeature,
  filteredRowModel: createFilteredRowModel(),
  sortedRowModel: createSortedRowModel(),
});

type EntryRow = Row<typeof registerFeatures, RegisterEntry>;

/** 还没有经办律师的，筛选时单列一项 */
export const NO_LAWYER = '';

const byText = (row: EntryRow, id: string, query: string) =>
  textMatches(row.getValue<string>(id), query);
const byDay = (row: EntryRow, id: string, range: DateRange) =>
  inRange(row.getValue<string | undefined>(id) ?? null, range);
const oneOf = (row: EntryRow, id: string, chosen: string[]) =>
  chosen.includes(row.getValue<string | undefined>(id) ?? NO_LAWYER);
const chinese = (a: EntryRow, b: EntryRow, id: string) =>
  a.getValue<string>(id).localeCompare(b.getValue<string>(id), 'zh');
const plain = (a: EntryRow, b: EntryRow, id: string) => {
  const [x, y] = [a.getValue<string>(id), b.getValue<string>(id)];
  return x < y ? -1 : x > y ? 1 : 0;
};
const bySeconds = (key: 'started_at' | 'generated_at') => (a: EntryRow, b: EntryRow) =>
  (a.original[key] ?? 0) - (b.original[key] ?? 0);

const helper = createColumnHelper<typeof registerFeatures, RegisterEntry>();

// 空着的（没有经办律师、还没生成）不论升序降序都排在最后
export const registerColumns = helper.columns([
  helper.accessor('defendant', { id: 'defendant', filterFn: byText, sortFn: chinese }),
  helper.accessor('contract_no', { id: 'contract_no', filterFn: byText, sortFn: plain }),
  helper.accessor('received_on', { id: 'received_on', filterFn: byDay, sortFn: plain, sortDescFirst: true }),
  helper.accessor('status', {
    id: 'status',
    filterFn: oneOf,
    sortFn: (a, b) => STATUS_ORDER.indexOf(a.original.status) - STATUS_ORDER.indexOf(b.original.status),
  }),
  helper.accessor((e) => e.lawyer ?? undefined, {
    id: 'lawyer',
    filterFn: oneOf,
    sortFn: chinese,
    sortUndefined: 'last',
  }),
  helper.accessor((e) => dayOf(e.started_at) ?? undefined, {
    id: 'started_at',
    filterFn: byDay,
    sortFn: bySeconds('started_at'),
    sortDescFirst: true,
    sortUndefined: 'last',
  }),
  helper.accessor((e) => dayOf(e.generated_at) ?? undefined, {
    id: 'generated_at',
    filterFn: byDay,
    sortFn: bySeconds('generated_at'),
    sortDescFirst: true,
    sortUndefined: 'last',
  }),
  helper.accessor('note', { id: 'note', filterFn: byText, sortFn: chinese }),
]);

/** 默认只看当月收到的 */
export function defaultFilters(today: string): ColumnFiltersState {
  return [{ id: 'received_on', value: monthRange(today.slice(0, 7)) }];
}
