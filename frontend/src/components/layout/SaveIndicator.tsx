// 顶栏里的保存状态：律师随时能看到修改存上没有
import { CircleAlert, CircleCheck, Loader2 } from 'lucide-react';
import type { SavePhase } from '@/lib/auto-save';
import { cn } from '@/lib/utils';

const TEXT: Record<SavePhase, string> = {
  saved: '已保存',
  saving: '保存中…',
  retrying: '没存上，正在重试',
  login: '没存上，请重新登录',
  conflict: '别处改过',
  expired: '已到期，未保存',
};

export function SaveIndicator({ phase }: { phase: SavePhase }) {
  const Icon = phase === 'saved' ? CircleCheck : phase === 'saving' ? Loader2 : CircleAlert;
  const failed = phase !== 'saved' && phase !== 'saving';
  return (
    <span
      role="status"
      className={cn(
        'flex shrink-0 items-center gap-1 whitespace-nowrap text-xs',
        failed ? 'font-medium text-destructive' : 'text-muted-foreground',
      )}
    >
      <Icon className={cn('h-3.5 w-3.5', phase === 'saving' && 'animate-spin')} aria-hidden />
      {TEXT[phase]}
    </span>
  );
}
