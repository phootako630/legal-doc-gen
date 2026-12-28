// 打开页面时一直连不上服务器：查不到是谁登录，不进系统，提示稍后重试
import { CloudOff } from 'lucide-react';
import { AuthButton } from './AuthButton';
import { AuthLayout } from './AuthLayout';

export function OfflinePage({ onRetry }: { onRetry: () => void }) {
  return (
    <AuthLayout title="暂时连不上服务器">
      <p role="alert" className="flex items-start gap-1.5 text-sm leading-relaxed">
        <CloudOff className="mt-1 h-4 w-4 shrink-0 text-status-review" />
        可能是系统正在更新或网络不稳，请稍后重试
      </p>
      <AuthButton onClick={onRetry}>重试</AuthButton>
    </AuthLayout>
  );
}
