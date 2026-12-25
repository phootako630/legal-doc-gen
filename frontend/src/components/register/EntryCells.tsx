// 登记的状态、时间、超期天数怎么显示：管理员的起诉登记表与律师的「分给我的起诉要求」共用
import { EmptyCell } from '@/components/layout/DataTable';
import { Badge } from '@/components/ui/badge';
import { daysSince, type RegisterStatus } from '@/lib/register';
import { shortDay, shortTime, weekday } from '@/lib/short-time';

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

/** 收到邮件的日期；超过 OVERDUE_DAYS 天没开始的，下面写明邮件到了多少天。不写「已收到」：那是律师点的确认 */
export function Received({ day, today, overdue }: {
  day: string;
  today: string;
  overdue: boolean;
}) {
  return (
    <>
      {shortDay(day, today)}
      {overdue ? (
        <span className="block text-xs font-medium text-status-missing">
          邮件已到 {daysSince(day, today)} 天
        </span>
      ) : (
        <span className="block text-xs text-muted-foreground">{weekday(day)}</span>
      )}
    </>
  );
}

/** 开始、生成的时间，各占一行；都没有写「—」 */
export function Progress({ entry, today }: {
  entry: { started_at: number | null; generated_at: number | null };
  today: string;
}) {
  const { started_at, generated_at } = entry;
  if (started_at === null && generated_at === null) return <EmptyCell />;
  return (
    <>
      {started_at !== null && (
        <span className="block text-xs text-muted-foreground">开始 {shortTime(started_at, today)}</span>
      )}
      {generated_at !== null && (
        <span className="block text-xs">生成 {shortTime(generated_at, today)}</span>
      )}
    </>
  );
}
