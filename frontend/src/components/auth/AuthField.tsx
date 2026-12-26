// 登录前页面的输入框：标签 + 下划线式输入；聚焦时下划线换成轿厢的橙色，去掉 shadcn 默认的外圈
import type { ComponentProps } from 'react';
import { Input } from '@/components/ui/input';

interface AuthFieldProps extends Omit<ComponentProps<'input'>, 'onChange' | 'className'> {
  label: string;
  onChange: (value: string) => void;
}

export function AuthField({ label, onChange, ...input }: AuthFieldProps) {
  return (
    <label className="block">
      <span className="text-sm font-medium text-foreground">{label}</span>
      <Input
        {...input}
        onChange={(e) => onChange(e.target.value)}
        className="h-12 rounded-none border-0 border-b-2 border-primary px-0.5 text-base focus-visible:border-auth-accent focus-visible:shadow-[0_2px_0_var(--auth-accent)] focus-visible:ring-0 md:text-base"
      />
    </label>
  );
}
