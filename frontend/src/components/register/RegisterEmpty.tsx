// 表格里一条都没有时：说明是没收到、还是被筛掉了，并给出下一步
import { FileSearch } from 'lucide-react';
import { Button } from '@/components/ui/button';
import {
  isNarrowed,
  oneMonth,
  periodLabel,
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

function emptyTitle(filters: RegisterFilters): string {
  if (isNarrowed(filters)) return '没有符合条件的登记';
  const { period } = filters;
  if (period.kind === 'months') return `${periodLabel(period)}没有收到起诉要求`;
  return period.kind === 'all' ? '还没有登记' : `没有${periodLabel(period)}登记了`;
}

export function RegisterEmpty({ filters, currentMonth, busy, onPeriod, onClear, onAdd }: RegisterEmptyProps) {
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
