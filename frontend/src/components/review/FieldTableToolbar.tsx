// 字段审核表的工具栏：各状态计数、分组跳转（每组需处理数）、「只看需处理的」开关、重算失败的提示
import { RECHECK_FAILED_NOTE } from '@/lib/live-validations';
import { cn } from '@/lib/utils';

export interface GroupJump {
  title: string;
  attention: number;
}

interface FieldTableToolbarProps {
  total: number;
  counts: Record<string, number>;
  attentionCount: number;
  /** 是否显示「只看需处理的」开关（勾着时即使已无需处理的也显示，见 field-groups.attentionView） */
  showToggle: boolean;
  onlyAttention: boolean;
  onOnlyAttentionChange: (v: boolean) => void;
  groups: GroupJump[];
  onJump: (index: number) => void;
  /** 最近一次重算失败：提示表里的值与状态可能不是最新 */
  stale: boolean;
}

const STATUS_COUNTS = [
  { key: 'missing', label: '缺失', dot: 'bg-status-missing', text: 'text-status-missing' },
  { key: 'conflict', label: '冲突', dot: 'bg-status-conflict', text: 'text-status-conflict' },
  { key: 'ocr_uncertain', label: '待核实', dot: 'bg-status-review', text: 'text-status-review' },
] as const;

export function FieldTableToolbar({
  total,
  counts,
  attentionCount,
  showToggle,
  onlyAttention,
  onOnlyAttentionChange,
  groups,
  onJump,
  stale,
}: FieldTableToolbarProps) {
  return (
    <div className="flex flex-col gap-2 border-b border-border px-4 py-3">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs">
        <span className="text-sm font-semibold">字段审核</span>
        <span className="text-muted-foreground">共 {total} 个字段</span>
        {STATUS_COUNTS.map(
          (s) =>
            (counts[s.key] ?? 0) > 0 && (
              <span key={s.key} className={cn('flex items-center gap-1 font-medium', s.text)}>
                <span className={cn('inline-block h-1.5 w-1.5 rounded-full', s.dot)} />
                {counts[s.key]} 项{s.label}
              </span>
            ),
        )}
        <span className="ml-auto text-muted-foreground">
          点击值可直接编辑，改过的显示为蓝色；↑ / ↓ 切换字段，回车编辑
        </span>
      </div>

      <div className="flex flex-wrap items-center gap-1.5">
        {groups.map((g, i) => (
          <button
            key={g.title}
            type="button"
            onClick={() => onJump(i)}
            className="flex items-center gap-1.5 rounded-md border border-border bg-white px-2.5 py-1 text-xs font-medium transition-colors hover:border-primary/40 hover:bg-accent"
          >
            {g.title}
            {g.attention > 0 && (
              <span className="rounded bg-muted px-1 text-[11px] text-muted-foreground">
                {g.attention}
              </span>
            )}
          </button>
        ))}
        {showToggle && (
          <label className="ml-auto flex cursor-pointer items-center gap-1.5 text-xs text-foreground">
            <input
              type="checkbox"
              checked={onlyAttention}
              onChange={(e) => onOnlyAttentionChange(e.target.checked)}
              className="h-3.5 w-3.5 accent-primary"
            />
            只看需处理的（{attentionCount}）
          </label>
        )}
      </div>

      {stale && (
        <p
          role="status"
          className="rounded-md bg-status-review-bg px-2 py-1.5 text-xs text-status-review"
        >
          {RECHECK_FAILED_NOTE}
        </p>
      )}
    </div>
  );
}
