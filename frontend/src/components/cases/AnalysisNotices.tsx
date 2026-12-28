// 右下角的提醒（#373）：分析结束时弹出，在任何页面都能看到。不会自己消失，免得律师走开时错过；点开或关掉才没有
import { useState } from 'react';
import { CircleCheck, CircleHelp, Loader2, TriangleAlert, X } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { caseName } from '@/lib/case-list';
import { noticeText, type NoticeText } from '@/lib/case-watch';
import type { CaseSummary } from '@/lib/types';
import { cn } from '@/lib/utils';

const ICON: Record<NoticeText['tone'], { icon: typeof X; className: string }> = {
  done: { icon: CircleCheck, className: 'text-status-ok' },
  ask: { icon: CircleHelp, className: 'text-status-conflict' },
  failed: { icon: TriangleAlert, className: 'text-destructive' },
};

interface AnalysisNoticesProps {
  notices: CaseSummary[];
  /** 打开案件；打不开时抛中文错误 */
  onOpen: (runId: string) => Promise<void>;
  onDismiss: (runId: string) => void;
}

// bottom-28：让开审核页底部的「确认并生成起诉状」
export function AnalysisNotices({ notices, onOpen, onDismiss }: AnalysisNoticesProps) {
  return (
    <div
      role="status"
      aria-label="分析结束提醒"
      className="pointer-events-none fixed bottom-28 right-6 z-40 flex max-h-[70vh] w-80 flex-col gap-3 overflow-y-auto"
    >
      {notices.map((c) => (
        <AnalysisNotice
          key={c.run_id}
          summary={c}
          onOpen={() => onOpen(c.run_id)}
          onDismiss={() => onDismiss(c.run_id)}
        />
      ))}
    </div>
  );
}

interface AnalysisNoticeProps {
  summary: CaseSummary;
  onOpen: () => Promise<void>;
  onDismiss: () => void;
}

function AnalysisNotice({ summary, onOpen, onDismiss }: AnalysisNoticeProps) {
  const [opening, setOpening] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const { name, hint } = caseName(summary);
  const { title, detail, tone } = noticeText(summary);
  const { icon: Icon, className } = ICON[tone];

  const open = async () => {
    setOpening(true);
    setError(null);
    try {
      await onOpen();
    } catch (err) {
      setError(err instanceof Error ? err.message : '打开案件失败，请重试');
    } finally {
      setOpening(false);
    }
  };

  return (
    <div className="pointer-events-auto rounded-lg border border-border bg-card p-4 shadow-lg">
      <div className="flex items-start gap-3">
        <Icon className={cn('mt-0.5 h-5 w-5 shrink-0', className)} />
        <div className="min-w-0 flex-1 space-y-1">
          <p className="text-sm font-semibold">{title}</p>
          <p className="break-words text-sm">{name}</p>
          {hint && <p className="break-words text-xs text-muted-foreground">材料：{hint}</p>}
          <p className="text-xs text-muted-foreground">{detail}</p>
        </div>
        <button
          type="button"
          aria-label={`关闭提醒：${name}`}
          onClick={onDismiss}
          className="shrink-0 rounded-md p-0.5 text-muted-foreground outline-none hover:bg-muted hover:text-foreground focus-visible:ring-3 focus-visible:ring-ring/50"
        >
          <X className="h-4 w-4" />
        </button>
      </div>
      {error && (
        <p role="alert" className="mt-2 text-xs text-destructive">
          {error}
        </p>
      )}
      <Button
        size="sm"
        aria-label={`打开分析结束的案件：${name}`}
        onClick={() => void open()}
        disabled={opening}
        className="mt-3 w-full"
      >
        {opening && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
        打开案件
      </Button>
    </div>
  );
}
