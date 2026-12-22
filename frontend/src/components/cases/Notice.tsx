// 案件顶部一条提醒的样式：urgent 为红色，其余为黄色
import type { ReactNode } from 'react';
import { TriangleAlert } from 'lucide-react';
import { Alert, AlertDescription } from '@/components/ui/alert';
import { cn } from '@/lib/utils';

export function Notice({ urgent, children }: { urgent?: boolean; children: ReactNode }) {
  return (
    <Alert className={urgent ? 'border-red-300 bg-red-50' : 'border-amber-200 bg-amber-50'}>
      <TriangleAlert className={cn('h-4 w-4', urgent ? 'text-red-600' : 'text-amber-600')} />
      <AlertDescription className={urgent ? 'text-red-900' : 'text-amber-900'}>
        {children}
      </AlertDescription>
    </Alert>
  );
}
