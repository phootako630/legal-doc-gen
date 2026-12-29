// 三个子步骤的进度展示：pending → active（spinner）→ done（绿勾）→ error（红叉 + 摘要）
import { Notice } from '@/components/layout/Notice';
import { cn } from '@/lib/utils';
import { CheckCircle2, XCircle, Loader2, Circle } from 'lucide-react';
import { Button } from '@/components/ui/button';

export type SubStepStatus = 'pending' | 'active' | 'done' | 'error';

export interface SubStep {
  label: string;
  status: SubStepStatus;
  summary?: string;    // 完成时显示的摘要文字
  error?: string;      // 失败时的错误信息
  activeHint?: string; // 进行中时显示的提示（如已用时、预计耗时）
}

interface StepProgressProps {
  steps: SubStep[];
  onRetry?: () => void;
}

function StatusIcon({ status }: { status: SubStepStatus }) {
  if (status === 'done')    return <CheckCircle2 className="h-4 w-4 text-status-ok" />;
  if (status === 'error')   return <XCircle className="h-4 w-4 text-destructive" />;
  if (status === 'active')  return <Loader2 className="h-4 w-4 animate-spin text-primary" />;
  return <Circle className="h-4 w-4 text-border" />;
}

export function StepProgress({ steps, onRetry }: StepProgressProps) {
  return (
    <div className="flex flex-col">
      {steps.map((step, idx) => {
        const isLast = idx === steps.length - 1;
        return (
          <div key={step.label} className="flex gap-4">
            {/* 左侧：图标 + 连接线 */}
            <div className="flex flex-col items-center">
              <div className="flex h-5 w-5 shrink-0 items-center justify-center">
                <StatusIcon status={step.status} />
              </div>
              {!isLast && (
                <div
                  className={cn(
                    'mt-2 w-px flex-1 rounded-full transition-colors duration-700',
                    step.status === 'done' ? 'bg-status-ok' : 'bg-border',
                  )}
                  style={{ minHeight: '2.5rem' }}
                />
              )}
            </div>

            {/* 右侧：标签 + 摘要/错误 */}
            <div className={cn('pb-6', isLast && 'pb-0')}>
              <p
                className={cn(
                  'text-sm font-semibold leading-5',
                  step.status === 'active'  && 'text-primary',
                  step.status === 'done'    && 'text-foreground',
                  step.status === 'error'   && 'text-destructive',
                  step.status === 'pending' && 'text-muted-foreground/50',
                )}
              >
                {step.label}
                {step.status === 'active' && (
                  <span className="ml-2 text-xs font-normal text-muted-foreground">处理中…</span>
                )}
              </p>

              {step.status === 'active' && step.activeHint && (
                <p className="mt-0.5 text-xs text-muted-foreground">{step.activeHint}</p>
              )}

              {step.status === 'done' && step.summary && (
                <p className="mt-0.5 text-xs text-status-ok">{step.summary}</p>
              )}

              {step.status === 'error' && (
                <div className="mt-2 flex flex-col gap-2">
                  {step.error && (
                    <Notice tone="error" dense icon={null} className="text-xs">{step.error}</Notice>
                  )}
                  {onRetry && (
                    <Button size="sm" variant="outline" onClick={onRetry} className="w-fit">
                      重试
                    </Button>
                  )}
                </div>
              )}
            </div>
          </div>
        );
      })}
    </div>
  );
}
