// 打开页面时一直连不上服务器：查不到是谁登录，不进系统，提示稍后重试
import { CloudOff } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { AuthCard } from './AuthCard';

export function OfflinePage({ onRetry }: { onRetry: () => void }) {
  return (
    <AuthCard>
      <div className="space-y-5 text-center">
        <CloudOff className="mx-auto h-8 w-8 text-amber-600" />
        <h2 className="text-base font-semibold">暂时连不上服务器</h2>
        <p role="alert" className="text-sm leading-relaxed text-muted-foreground">
          可能是系统正在更新或网络不稳，请稍后重试
        </p>
        <Button onClick={onRetry} className="h-10 w-full">
          重试
        </Button>
      </div>
    </AuthCard>
  );
}
