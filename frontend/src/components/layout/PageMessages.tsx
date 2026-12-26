// 页面底部浮着的操作结果：失败原因、成功说明。不占页面位置，出现、消失时表格都不跳动；滚到哪里操作都看得到
import { useEffect } from 'react';
import { CircleCheck, TriangleAlert, X } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { cn } from '@/lib/utils';

interface PageMessagesProps {
  error: string | null;
  onDismissError: () => void;
  notice?: string | null;
  /** 点「×」或时间到了；要传固定的函数，换了会重新计时。只关成功说明，同时出现的失败原因留着 */
  onDismissNotice?: () => void;
}

/** 成功说明自己消失；失败原因要律师看到，只能手动关掉，或在下一次操作时换掉 */
const NOTICE_MS = 10_000;

function Message({ failed, text, onDismiss }: {
  failed?: boolean;
  text: string;
  onDismiss: () => void;
}) {
  const Icon = failed ? TriangleAlert : CircleCheck;
  return (
    <div
      className={cn(
        'pointer-events-auto flex max-h-[50vh] items-start gap-2 overflow-y-auto rounded-lg border bg-card py-2 pr-2 pl-4 text-sm shadow-lg',
        failed ? 'border-status-missing-border text-status-missing' : 'border-border',
      )}
    >
      <Icon className={cn('mt-1 size-4 shrink-0', !failed && 'text-status-ok')} />
      <p className="py-0.5 break-words whitespace-pre-line">{text}</p>
      <Button size="icon-sm" variant="ghost" aria-label="关闭提示" onClick={onDismiss}>
        <X />
      </Button>
    </div>
  );
}

export function PageMessages(props: PageMessagesProps) {
  const { error, onDismissError, notice, onDismissNotice } = props;
  useEffect(() => {
    if (!notice || !onDismissNotice) return;
    const timer = setTimeout(onDismissNotice, NOTICE_MS);
    return () => clearTimeout(timer);
  }, [notice, onDismissNotice]);
  return (
    <div className="pointer-events-none fixed inset-x-0 bottom-6 z-40 mx-auto flex w-fit max-w-xl flex-col gap-2 px-4">
      {/* 两个外框一直留着：读屏软件只念已有的 status 里新出现的字 */}
      <div role="alert">
        {error && <Message failed text={error} onDismiss={onDismissError} />}
      </div>
      <div role="status">
        {notice && onDismissNotice && <Message text={notice} onDismiss={onDismissNotice} />}
      </div>
    </div>
  );
}
