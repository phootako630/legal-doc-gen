// 刚生成的邀请 / 重设链接：逐条复制发给本人。链接只显示这一次，所以点弹窗外面不关闭
import { useState } from 'react';
import { Check, Copy } from 'lucide-react';
import { Button } from '@/components/ui/button';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { buildAccountLink, formatTime } from '@/lib/account-links';
import type { IssuedLink } from '@/lib/accounts-api';
import { copyText } from '@/lib/clipboard';

interface IssuedLinksDialogProps {
  links: IssuedLink[];
  onClose: () => void;
}

export function IssuedLinksDialog({ links, onClose }: IssuedLinksDialogProps) {
  const [copied, setCopied] = useState<string[]>([]);
  /** 没能自动复制的那一条 */
  const [failed, setFailed] = useState<string | null>(null);
  const isReset = links[0]?.kind === 'reset';

  const copy = async (link: IssuedLink) => {
    const url = buildAccountLink(link.kind, link.token, window.location.origin);
    const ok = await copyText(url);
    if (ok) setCopied((ids) => [...ids, link.id]);
    setFailed(ok ? null : link.id);
  };

  return (
    <Dialog
      open
      disablePointerDismissal
      onOpenChange={(open) => !open && onClose()}
    >
      <DialogContent className="sm:max-w-xl">
        <DialogHeader>
          <DialogTitle>{isReset ? '重设链接已生成' : `已生成 ${links.length} 条邀请链接`}</DialogTitle>
          <DialogDescription>
            请{links.length > 1 ? '逐条' : ''}复制链接，用微信发给本人，不要发到群里。链接只能用一次，有效期见下方；关闭这个窗口后就看不到了，只能重新生成。
          </DialogDescription>
        </DialogHeader>
        <ul className="max-h-[50vh] space-y-3 overflow-y-auto p-0.5">
          {links.map((link) => {
            const done = copied.includes(link.id);
            return (
              <li key={link.id} className="space-y-1.5">
                <p className="flex items-baseline justify-between gap-3">
                  <span className="text-sm font-medium">{link.display_name}</span>
                  {/* 没能复制时换掉有效期，不另占一行，弹窗不跳动 */}
                  {failed === link.id ? (
                    <span role="alert" className="text-xs text-destructive">
                      没能自动复制，请点一下链接，手动全选复制
                    </span>
                  ) : (
                    <span className="text-xs text-muted-foreground">
                      {formatTime(link.expires_at)} 前有效
                    </span>
                  )}
                </p>
                <div className="flex gap-2">
                  <Input
                    readOnly
                    value={buildAccountLink(link.kind, link.token, window.location.origin)}
                    aria-label={`${link.display_name}的链接`}
                    onFocus={(e) => e.target.select()}
                    className="text-muted-foreground"
                  />
                  <Button variant={done ? 'outline' : 'default'} onClick={() => void copy(link)}>
                    {done ? <Check className="h-4 w-4" /> : <Copy className="h-4 w-4" />}
                    {done ? '已复制' : '复制链接'}
                  </Button>
                </div>
              </li>
            );
          })}
        </ul>
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>
            完成
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
