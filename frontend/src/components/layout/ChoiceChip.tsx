// 几个里选一个的小方块（反馈分类、材料来源、候选值）：选中的描主色边、铺浅底，不用实心主色，免得和主按钮混淆
import type { ComponentProps } from 'react';
import { cn } from '@/lib/utils';

interface ChoiceChipProps extends ComponentProps<'button'> {
  selected: boolean;
}

export function ChoiceChip({ selected, className, ...props }: ChoiceChipProps) {
  return (
    <button
      type="button"
      // 传了 role（单选、标签页）的，由调用方用 aria-checked / aria-selected 说明选中
      aria-pressed={props.role ? undefined : selected}
      className={cn(
        'max-w-full rounded-md border px-3 py-1 text-xs transition-colors outline-none',
        'focus-visible:ring-3 focus-visible:ring-ring/50 disabled:opacity-50',
        selected
          ? 'border-primary bg-primary/5 text-primary'
          : 'border-border bg-card text-foreground hover:border-primary',
        className,
      )}
      {...props}
    />
  );
}
