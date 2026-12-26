// 「起诉登记表」页（仅管理员，#392）：登记收到的起诉要求，对照系统里做没做过。看不到别人案件的内容
import { Loader2, RefreshCw, TriangleAlert } from 'lucide-react';
import { PageMessages } from '@/components/layout/PageMessages';
import { TableSkeleton } from '@/components/layout/TableSkeleton';
import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';
import { useRegister } from '@/hooks/useRegister';
import { RegisterBoard } from './RegisterBoard';

interface RegisterPageProps {
  /** 收到超过 OVERDUE_DAYS 天仍没开始的件数变了：左侧导航跟着更新 */
  onOverdue: (count: number) => void;
}

export function RegisterPage({ onOverdue }: RegisterPageProps) {
  const { data, error, notice, busy, run, dismissError, dismissNotice } = useRegister(onOverdue);
  return (
    <div className="space-y-6">
      {data && !data.synced && (
        <p role="alert" className="rounded-lg border border-status-review-border bg-status-review-bg px-4 py-3 text-sm">
          有案件的最新情况暂时读不出来，下面的状态可能不是最新的，请稍后刷新。
        </p>
      )}
      {data && <RegisterBoard data={data} busy={busy} run={run} />}
      {/* 第一次没读到，表格上方的「刷新」还没有，先在最上面放一个，原因或骨架在它下面，重试时位置不变。
          重试时 error 先清空，所以也看 busy，按钮不会中途消失、丢掉焦点 */}
      {!data && (error || busy) && (
        <Button
          variant="outline"
          disabled={busy}
          focusableWhenDisabled
          onClick={() => void run(async () => {})}
          className="aria-disabled:pointer-events-none aria-disabled:opacity-50"
        >
          {busy ? <Loader2 className="animate-spin" /> : <RefreshCw />}
          刷新
        </Button>
      )}
      {!data && error && (
        <p
          role="alert"
          className="flex items-start gap-2 rounded-lg border border-status-missing-border bg-status-missing-bg px-4 py-3 text-sm text-status-missing"
        >
          <TriangleAlert className="mt-0.5 h-4 w-4 shrink-0" />
          {error}
        </p>
      )}
      {!data && !error && (
        <div className="space-y-4">
          <Skeleton className="h-9 w-72" />
          <Skeleton className="h-9 w-full" />
          <TableSkeleton label="正在读取起诉登记表" columns={8} rows={8} tall />
        </div>
      )}
      {/* 一次都没读到时，原因写在页面上 */}
      <PageMessages
        error={data ? error : null}
        onDismissError={dismissError}
        notice={notice}
        onDismissNotice={dismissNotice}
      />
    </div>
  );
}
