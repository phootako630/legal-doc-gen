// 顶栏里的紧凑步骤条：一行显示 4 步流程的当前进度（已完成打勾、当前步高亮）。
// 顶栏（@container）不足 60rem 时只有当前步显示文字，其余步只留序号（文字留给读屏、悬停可见），
// 否则窄窗口下步骤条会盖住左侧页面标题；手机宽度只留当前步

import { Check } from 'lucide-react';
import { cn } from '@/lib/utils';
import type { FlowStep } from '@/lib/types';

const STEPS: { key: FlowStep; label: string }[] = [
  { key: 'upload',     label: '上传材料' },
  { key: 'processing', label: '智能分析' },
  { key: 'review',     label: '审核确认' },
  { key: 'preview',    label: '预览下载' },
];

const STEP_INDEX: Record<FlowStep, number> = {
  upload: 0, processing: 1, review: 2, preview: 3,
};

interface StepperProps {
  currentStep: FlowStep;
}

export function Stepper({ currentStep }: StepperProps) {
  const currentIdx = STEP_INDEX[currentStep];

  return (
    <nav aria-label="流程步骤">
      <ol className="flex items-center gap-2">
        {STEPS.map((step, idx) => {
          const isDone = idx < currentIdx;
          const isActive = idx === currentIdx;
          return (
            <li
              key={step.key}
              className={cn('flex items-center gap-2', !isActive && 'max-sm:hidden')}
            >
              <span
                aria-current={isActive ? 'step' : undefined}
                title={isActive ? undefined : step.label}
                className={cn(
                  'flex items-center gap-1.5 rounded-full py-1 pl-1 pr-2.5 text-xs font-medium whitespace-nowrap',
                  isActive && 'bg-primary text-primary-foreground',
                  isDone && 'text-primary',
                  !isDone && !isActive && 'text-muted-foreground',
                  !isActive && '@max-[60rem]:pr-1',
                )}
              >
                <span
                  className={cn(
                    'flex h-5 w-5 items-center justify-center rounded-full text-[11px] font-semibold',
                    isActive && 'bg-primary-foreground text-primary',
                    isDone && 'bg-primary text-primary-foreground',
                    !isDone && !isActive && 'border border-border bg-white',
                  )}
                >
                  {isDone ? <Check className="h-3 w-3" strokeWidth={3} /> : idx + 1}
                </span>
                <span className={cn(!isActive && '@max-[60rem]:sr-only')}>{step.label}</span>
              </span>
              {idx < STEPS.length - 1 && (
                <span
                  aria-hidden
                  className={cn(
                    'h-px w-6 @max-[60rem]:w-3 max-sm:hidden',
                    idx < currentIdx ? 'bg-primary' : 'bg-border',
                  )}
                />
              )}
            </li>
          );
        })}
      </ol>
    </nav>
  );
}
