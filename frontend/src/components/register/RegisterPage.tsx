// 「起诉登记表」页（仅管理员，#392）：登记收到的起诉要求，对照系统里做没做过。看不到别人案件的内容
import { Loader2, RefreshCw, TriangleAlert } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { useRegister } from '@/hooks/useRegister';
import { RegisterBoard } from './RegisterBoard';

interface RegisterPageProps {
  /** 收到超过 OVERDUE_DAYS 天仍没开始的件数变了：左侧导航跟着更新 */
  onOverdue: (count: number) => void;
}

export function RegisterPage({ onOverdue }: RegisterPageProps) {
  const { data, error, notice, busy, run } = useRegister(onOverdue);
  return (
    <div className="space-y-6">
      {/* 吸在顶栏下方：登记多时在列表底部操作，失败原因也看得到 */}
      {error && (
        <p
          role="alert"
          className="sticky top-[calc(var(--spacing-header)+0.75rem)] z-10 flex items-start gap-2 rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-destructive"
        >
          <TriangleAlert className="mt-0.5 h-4 w-4 shrink-0" />
          {error}
        </p>
      )}
      {data && !data.synced && (
        <p role="alert" className="rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900">
          有案件的最新情况暂时读不出来，下面的状态可能不是最新的，请稍后刷新。
        </p>
      )}
      <div className="flex items-center justify-between gap-3">
        <p role="status" className="text-sm text-status-ok">{notice}</p>
        <Button variant="outline" size="sm" disabled={busy} onClick={() => void run(async () => {})}>
          <RefreshCw className={busy ? 'animate-spin' : undefined} />
          刷新
        </Button>
      </div>
      {data ? (
        <RegisterBoard data={data} busy={busy} run={run} />
      ) : (
        !error && <Loader2 className="h-5 w-5 animate-spin text-muted-foreground" />
      )}
    </div>
  );
}
