// 按状态筛选：每个状态写着件数，前面的圆点与表格里状态的颜色一致；没有这个状态的，圆点是空心的
import type { StatusTab } from '@/lib/register-filter';
import { cn } from '@/lib/utils';

const DOT: Record<Exclude<StatusTab, 'all'>, string> = {
  not_started: 'border-muted-foreground bg-muted-foreground',
  check: 'border-status-conflict bg-status-conflict',
  in_progress: 'border-sky-600 bg-sky-600',
  expired: 'border-status-missing bg-status-missing',
  done: 'border-status-ok bg-status-ok',
};

interface StatusTabsProps {
  tabs: { key: StatusTab; label: string; count: number }[];
  value: StatusTab;
  onChange: (tab: StatusTab) => void;
}

export function StatusTabs({ tabs, value, onChange }: StatusTabsProps) {
  return (
    <div role="group" aria-label="按状态筛选" className="flex flex-wrap gap-0.5 rounded-lg bg-muted p-1">
      {tabs.map(({ key, label, count }) => (
        <button
          key={key}
          type="button"
          aria-pressed={key === value}
          onClick={() => onChange(key)}
          className={cn(
            'flex h-7 items-center gap-1.5 rounded-md px-2.5 text-sm transition-colors outline-none focus-visible:ring-3 focus-visible:ring-ring/50',
            key === value ? 'bg-background font-medium shadow-sm' : 'hover:bg-background/60',
            count === 0 && key !== value && 'text-muted-foreground',
          )}
        >
          {key !== 'all' && (
            <span
              aria-hidden
              className={cn(
                'size-2 rounded-full border-[1.5px]',
                count ? DOT[key] : 'border-muted-foreground/50',
              )}
            />
          )}
          {label}
          <span className="text-xs font-normal text-muted-foreground tabular-nums">{count}</span>
        </button>
      ))}
    </div>
  );
}
