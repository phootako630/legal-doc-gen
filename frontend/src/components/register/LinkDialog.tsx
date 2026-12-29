// 把一个案件关联到已有的登记：按被告或合同编号查找，选中一条
import { useState } from 'react';
import { Button } from '@/components/ui/button';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { STATUS_LABEL, textMatches, type RegisterCase, type RegisterEntry } from '@/lib/register';
import { shortDay } from '@/lib/short-time';

const SHOWN = 50;

interface LinkDialogProps {
  target: RegisterCase;
  entries: RegisterEntry[];
  busy: boolean;
  onChoose: (entry: RegisterEntry) => void;
  onClose: () => void;
}

export function LinkDialog({ target, entries, busy, onChoose, onClose }: LinkDialogProps) {
  const [query, setQuery] = useState('');
  const found = entries.filter((e) => textMatches(`${e.defendant} ${e.contract_no}`, query));
  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="sm:max-w-xl">
        <DialogHeader>
          <DialogTitle>关联已有登记</DialogTitle>
          <DialogDescription>
            案件：{target.defendant || '未识别被告'}，合同编号 {target.contract_no || '（空）'}
            。关联后，登记的状态更新为「{STATUS_LABEL.generated}」；标为「未用系统，已完成」「不用处理」的不变。
          </DialogDescription>
        </DialogHeader>
        <Input
          aria-label="查找登记"
          placeholder="输入被告名称或合同编号查找"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          className="h-9"
        />
        <ul className="max-h-80 divide-y divide-border overflow-y-auto rounded-lg border border-border">
          {found.length === 0 && (
            <li className="p-4 text-center text-muted-foreground">没有找到登记</li>
          )}
          {found.slice(0, SHOWN).map((e) => (
            <li key={e.id} className="flex items-center gap-3 px-3 py-2">
              <div className="min-w-0 flex-1">
                <p className="break-words font-medium">{e.defendant}</p>
                <p className="text-xs text-muted-foreground">
                  {e.contract_no} · {shortDay(e.received_on)}收到 · {STATUS_LABEL[e.status]}
                </p>
              </div>
              <Button size="sm" variant="outline" disabled={busy} onClick={() => onChoose(e)}>
                关联这条
              </Button>
            </li>
          ))}
        </ul>
        {found.length > SHOWN && (
          <p className="text-xs text-muted-foreground">
            只列出前 {SHOWN} 条，共 {found.length} 条，请输入更多文字缩小范围。
          </p>
        )}
      </DialogContent>
    </Dialog>
  );
}
