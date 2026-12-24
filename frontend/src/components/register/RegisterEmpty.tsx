// 表格里一条都没有时：说明是没有登记、还是被筛掉了，并给出下一步
import { FileSearch } from 'lucide-react';
import { Button } from '@/components/ui/button';
import {
  emptyTitle,
  isNarrowed,
  oneMonth,
  samePeriod,
  type Period,
  type RegisterFilters,
} from '@/lib/register-filter';

interface RegisterEmptyProps {
  filters: RegisterFilters;
  currentMonth: string;
  busy: boolean;
  onPeriod: (period: Period) => void;
  onClear: () => void;
  onAdd: () => void;
}

export function RegisterEmpty(props: RegisterEmptyProps) {
  const { filters, currentMonth, busy, onPeriod, onClear, onAdd } = props;
  const thisMonth = oneMonth(currentMonth);
  return (
    <div className="flex flex-col items-center gap-3 py-12 text-center">
      <FileSearch className="size-8 text-muted-foreground/60" />
      <p className="font-medium">{emptyTitle(filters)}</p>
      <div className="flex flex-wrap justify-center gap-2">
        {isNarrowed(filters) && (
          <Button variant="outline" onClick={onClear}>
            清除筛选
          </Button>
        )}
        {!samePeriod(filters.period, thisMonth) && (
          <Button variant="outline" onClick={() => onPeriod(thisMonth)}>
            看本月
          </Button>
        )}
        {filters.period.kind !== 'all' && (
          <Button variant="outline" onClick={() => onPeriod({ kind: 'all' })}>
            看全部月份
          </Button>
        )}
        <Button disabled={busy} onClick={onAdd}>新增登记</Button>
      </div>
    </div>
  );
}
