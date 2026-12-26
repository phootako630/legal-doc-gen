// 登录前页面的整宽方角按钮；处理中显示转圈并禁用
import type { ComponentProps } from 'react';
import { Loader2 } from 'lucide-react';
import { Button } from '@/components/ui/button';

interface AuthButtonProps extends Omit<ComponentProps<typeof Button>, 'className'> {
  loading?: boolean;
}

export function AuthButton({ loading = false, disabled, children, ...button }: AuthButtonProps) {
  return (
    <Button
      {...button}
      disabled={disabled || loading}
      className="h-13 w-full gap-2 rounded-none text-base"
    >
      {loading && <Loader2 className="h-4 w-4 animate-spin" />}
      {children}
    </Button>
  );
}
