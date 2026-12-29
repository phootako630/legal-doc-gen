// 表单里的一项：标签、输入框、说明上下排。标签离自己的输入框近、离上一项远，一眼看出谁跟谁
import type { ReactNode } from 'react';
import { cn } from '@/lib/utils';

interface FormFieldProps {
  label: string;
  /** 输入框下面的说明 */
  hint?: ReactNode;
  /** 控件自己带名字（日期选择、下拉框）时传：外层不用 label，标签文字用这个 id */
  labelId?: string;
  className?: string;
  children: ReactNode;
}

export function FormField({ label, hint, labelId, className, children }: FormFieldProps) {
  const Box = labelId ? 'div' : 'label';
  return (
    <Box className={cn('flex flex-col gap-1.5', className)}>
      <span id={labelId} className="text-sm font-medium">{label}</span>
      {children}
      {hint && <span className="text-xs text-muted-foreground">{hint}</span>}
    </Box>
  );
}
