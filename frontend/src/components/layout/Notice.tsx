// 各页面的提醒条：颜色按 tone 定，边框、内边距、图标对齐都在这里，调用方只给内容、图标和右侧的操作
import type { ComponentProps, ReactNode } from 'react';
import { TriangleAlert } from 'lucide-react';
import { cn } from '@/lib/utils';

/** error：出错或缺失；conflict：对不上；warning：请留意；info：告诉一声，不用处理 */
type NoticeTone = 'error' | 'conflict' | 'warning' | 'info';

const TONE: Record<NoticeTone, { box: string; icon: string }> = {
  error: { box: 'border-status-missing-border bg-status-missing-bg', icon: 'text-status-missing' },
  conflict: { box: 'border-status-conflict-border bg-status-conflict-bg', icon: 'text-status-conflict' },
  warning: { box: 'border-status-review-border bg-status-review-bg', icon: 'text-status-review' },
  info: { box: 'border-primary/30 bg-primary/5', icon: 'text-primary' },
};

interface NoticeProps {
  tone?: NoticeTone;
  /** 默认是三角警示；传 null 不显示 */
  icon?: ReactNode;
  /** 右侧的按钮；窄屏放不下时换到下一行 */
  action?: ReactNode;
  /** 用在面板、弹窗、列表行里面：内边距小一档 */
  dense?: boolean;
  /** 打开页面就在、不必打断读屏的，传 note */
  role?: 'alert' | 'status' | 'note';
  className?: string;
  children: ReactNode;
}

export function Notice({
  tone = 'warning',
  icon = <TriangleAlert className="size-4" />,
  action,
  dense,
  role = 'alert',
  className,
  children,
}: NoticeProps) {
  return (
    <div
      role={role}
      className={cn(
        'flex flex-wrap items-start rounded-lg border text-sm text-foreground',
        dense ? 'gap-2 px-3 py-2' : 'gap-3 px-4 py-3',
        TONE[tone].box,
        className,
      )}
    >
      {/* 图标跟着正文，窄屏只有右侧操作换行 */}
      <div className={cn('flex min-w-0 flex-1 basis-56 items-start', dense ? 'gap-2' : 'gap-3')}>
        {/* 高度取一行字：图标、按钮都对着第一行居中，不用各处试 margin */}
        {icon && <span className={cn('flex h-lh shrink-0 items-center', TONE[tone].icon)}>{icon}</span>}
        <div className="min-w-0 flex-1 break-words">{children}</div>
      </div>
      {action && <div className="flex h-lh shrink-0 items-center gap-2">{action}</div>}
    </div>
  );
}

/** 提醒条里的文字按钮（「查看」「知道了」），也可用在列表里（「展开」「收起」） */
export function NoticeLink({ className, ...props }: ComponentProps<'button'>) {
  return (
    <button
      type="button"
      className={cn(
        'shrink-0 rounded-sm font-medium underline underline-offset-2 outline-none hover:text-primary',
        'focus-visible:ring-3 focus-visible:ring-ring/50',
        className,
      )}
      {...props}
    />
  );
}
