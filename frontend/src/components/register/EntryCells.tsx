// 登记的状态、时间、超期天数怎么显示：管理员的起诉登记表与律师的「分给我的起诉要求」共用
import { Badge } from '@/components/ui/badge';
import { daysSince, formatDateTime, type RegisterStatus } from '@/lib/register';

const STATUS_CLASS: Record<RegisterStatus, string> = {
  not_started: 'border-border bg-muted text-foreground',
  check: 'border-status-conflict-border bg-status-conflict-bg text-status-conflict',
  in_progress: 'border-sky-200 bg-sky-50 text-sky-700',
  expired: 'border-status-missing-border bg-status-missing-bg text-status-missing',
  generated: 'border-status-ok-border bg-status-ok-bg text-status-ok',
  external: 'border-border bg-muted text-muted-foreground',
  ignored: 'border-border bg-muted text-muted-foreground',
};

export function StatusBadge({ status, label }: { status: RegisterStatus; label: string }) {
  return (
    <Badge variant="outline" className={STATUS_CLASS[status]}>
      {label}
    </Badge>
  );
}

/** 超过 OVERDUE_DAYS 天没开始的，写明收到多少天了 */
export function OverdueDays({ receivedOn, today }: { receivedOn: string; today: string }) {
  return (
    <span className="text-xs font-medium text-destructive">
      已收到 {daysSince(receivedOn, today)} 天
    </span>
  );
}

export function When({ seconds }: { seconds: number | null }) {
  if (seconds === null) return <span className="text-muted-foreground">—</span>;
  const [day, time] = formatDateTime(seconds).split(' ');
  return (
    <>
      {day}
      <span className="block text-xs text-muted-foreground">{time}</span>
    </>
  );
}
