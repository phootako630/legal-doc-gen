// 字段状态徽标（正常 / 缺失 / 冲突 / 待核实）：左侧字段表每一行与材料面板标题条共用，两边同款同文案。「正常」写普通文字，不用徽标。
import { Badge } from '@/components/ui/badge';
import { cn } from '@/lib/utils';
import type { FieldStatus } from '@/lib/types';

const STATUS_CONFIG: Record<Exclude<FieldStatus, 'normal'>, { label: string; className: string }> = {
  missing:       { label: '缺失',   className: 'border-status-missing-border  bg-status-missing-bg  text-status-missing  hover:bg-status-missing-bg' },
  conflict:      { label: '冲突',   className: 'border-status-conflict-border bg-status-conflict-bg text-status-conflict hover:bg-status-conflict-bg' },
  ocr_uncertain: { label: '待核实', className: 'border-status-review-border   bg-status-review-bg   text-status-review   hover:bg-status-review-bg' },
};

export function FieldStatusBadge({ status, className }: { status: FieldStatus; className?: string }) {
  if (status === 'normal') {
    // 与徽标同高，各行行高一致
    return <span className={cn('text-xs leading-5 text-status-ok', className)}>正常</span>;
  }
  const cfg = STATUS_CONFIG[status];
  return (
    <Badge
      variant="outline"
      className={cn('px-1.5 py-0.5 text-xs font-semibold', cfg.className, className)}
    >
      {cfg.label}
    </Badge>
  );
}
