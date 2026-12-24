// 起诉登记表各列的排序（TanStack Table）。筛选在 register-filter.ts，这里拿到的已经是要显示的登记
import {
  createColumnHelper,
  createSortedRowModel,
  rowSortingFeature,
  tableFeatures,
  type Row,
} from '@tanstack/react-table';
import { STATUS_ORDER, type RegisterEntry } from './register';

export const registerFeatures = tableFeatures({
  rowSortingFeature,
  sortedRowModel: createSortedRowModel(),
});

type EntryRow = Row<typeof registerFeatures, RegisterEntry>;

const chinese = (a: EntryRow, b: EntryRow, id: string) =>
  a.getValue<string>(id).localeCompare(b.getValue<string>(id), 'zh');
const plain = (a: EntryRow, b: EntryRow, id: string) => {
  const [x, y] = [a.getValue<string | number>(id), b.getValue<string | number>(id)];
  return x < y ? -1 : x > y ? 1 : 0;
};

const helper = createColumnHelper<typeof registerFeatures, RegisterEntry>();

// 空着的（没有律师、还没开始）不论升序降序都排在最后
export const registerColumns = helper.columns([
  helper.accessor('defendant', { id: 'defendant', sortFn: chinese }),
  helper.accessor('contract_no', { id: 'contract_no', sortFn: plain }),
  helper.accessor('received_on', { id: 'received_on', sortFn: plain, sortDescFirst: true }),
  // 数字列默认先降序；这里要先看没开始的
  helper.accessor((e) => STATUS_ORDER.indexOf(e.status), {
    id: 'status',
    sortFn: plain,
    sortDescFirst: false,
  }),
  // 与单元格里写在前面的名字一致：有人办了按经办律师，没有的按指派律师
  helper.accessor((e) => e.lawyer ?? e.assignee?.name, {
    id: 'person',
    sortFn: chinese,
    sortUndefined: 'last',
  }),
  // 最近一次进展：生成了按生成时间，没生成的按开始时间
  helper.accessor((e) => e.generated_at ?? e.started_at ?? undefined, {
    id: 'progress',
    sortFn: plain,
    sortDescFirst: true,
    sortUndefined: 'last',
  }),
  helper.accessor('note', { id: 'note', sortFn: chinese }),
]);
