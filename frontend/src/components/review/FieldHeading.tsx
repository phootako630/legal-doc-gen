// 材料面板顶部的标题条（MaterialPanel 用）：当前字段的名称、状态小标和值，下面放材料内容。
import type { ReactNode } from 'react';
import { cn } from '@/lib/utils';
import type { FieldStatus } from '@/lib/types';
import { FieldStatusBadge } from './FieldStatusBadge';

interface HeadingProps {
  label: string;
  value: string | null;
  /** 字段名旁的状态小标（与左侧字段表这一行同款）；正常值、断点页的候选值为 null，不出标 */
  status: FieldStatus | null;
}

export default function FieldHeading({ children, ...heading }: HeadingProps & { children: ReactNode }) {
  return (
    <div className="flex h-full min-h-0 flex-col gap-2">
      <HeadingBar {...heading} />
      <div className="min-h-0 flex-1">{children}</div>
    </div>
  );
}

/**
 * 顶部标题条：注明正在看哪个字段和它的值，律师盯着 PDF 看时不用回左侧找是哪一行，也能直接拿值对照这一页；值待核实、
 * 冲突或缺失时字段名旁出与左侧同款的状态小标，提醒这个值还不能直接用。左侧竖条、描边、浅底与左侧字段表的选中行一致
 * （主题色），一眼看出两边是同一个字段。不用琥珀色，免得和 PDF 上的命中框混在一起。值长时最多两行，悬停看全文
 */
function HeadingBar({ label, value, status }: HeadingProps) {
  return (
    <div
      data-testid="material-field-heading"
      className={cn(
        'shrink-0 rounded-md border border-primary/40 bg-primary/5 py-2 pl-4 pr-3',
        'shadow-[inset_3px_0_0_var(--color-primary)]',
      )}
    >
      <div className="flex min-w-0 items-center gap-2">
        <p className="min-w-0 truncate text-xs text-muted-foreground" title={label}>
          当前字段 · <span className="text-sm font-semibold text-foreground">{label}</span>
        </p>
        {status && <FieldStatusBadge status={status} className="shrink-0" />}
      </div>
      <p
        className={cn(
          'mt-0.5 line-clamp-2 break-all text-sm leading-snug',
          value ? 'text-foreground' : 'text-status-missing/70',
        )}
        title={value ?? undefined}
      >
        {value ?? '【待补充】'}
      </p>
    </div>
  );
}
