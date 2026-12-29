// 核对「请核对」的登记：左边是登记的内容，下面逐个列出可能是同一件的案件，由管理员确认是不是
import { useState } from 'react';
import { Notice } from '@/components/layout/Notice';
import { Button } from '@/components/ui/button';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import {
  entryLabel,
  type RegisterCase,
  type RegisterEntry,
} from '@/lib/register';
import { shortDay, shortTime } from '@/lib/short-time';

interface CheckDialogProps {
  entry: RegisterEntry;
  busy: boolean;
  onSame: (c: RegisterCase) => void;
  onDifferent: (c: RegisterCase) => void;
  onClose: () => void;
}

function Facts({ items }: { items: [string, string][] }) {
  return (
    <dl className="grid grid-cols-[7rem_1fr] gap-x-3 gap-y-1">
      {items.map(([label, text]) => (
        <div key={label} className="contents">
          <dt className="text-muted-foreground">{label}</dt>
          <dd className="break-words">{text || '（空）'}</dd>
        </div>
      ))}
    </dl>
  );
}

const CHECK_REASONS =
  '系统不能确定这些案件是不是这一条：被告名称相同但合同编号对不上；或者编号一致，但案件在收到邮件日期之前就开始了，' +
  '已经算在先登记的一条上，或另一条同编号的登记已对上别的案件、标为不用处理。';

export function CheckDialog({ entry, busy, onSame, onDifferent, onClose }: CheckDialogProps) {
  /** 点了「不是同一件」、等着再确认一次的案件 */
  const [confirming, setConfirming] = useState<string | null>(null);
  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="max-h-[85vh] overflow-y-auto sm:max-w-xl">
        <DialogHeader>
          <DialogTitle>是不是同一件？</DialogTitle>
          <DialogDescription>
            {CHECK_REASONS}
          </DialogDescription>
        </DialogHeader>
        <section className="rounded-lg bg-muted/50 p-3">
          <h3 className="mb-2 font-medium">登记的内容</h3>
          <Facts
            items={[
              ['被告名称', entry.defendant],
              ['合同编号', entry.contract_no],
              ['收到邮件', shortDay(entry.received_on)],
              ['备注', entry.note],
            ]}
          />
        </section>
        {entry.candidates.map((c) => (
          <section key={c.ref} className="space-y-3 rounded-lg border border-border p-3">
            <h3 className="font-medium">{c.lawyer ?? '某位律师'}在系统里做的案件</h3>
            <Facts
              items={[
                ['被告名称', c.defendant],
                ['合同编号', c.contract_no],
                ['项目', c.project_site],
                ['开始时间', shortTime(c.started_at)],
                ['起诉状生成时间', c.generated_at ? shortTime(c.generated_at) : '还没生成起诉状'],
              ]}
            />
            {c.counted_on && (
              <Notice icon={null} role="note" dense>
                这个案件现在算在 {entryLabel(c.counted_on.received_on, c.counted_on.note)}
                上。选「是同一件」会改算到这一条，原来那条按没有这个案件重新显示状态；选「不是同一件」，原来那条不变。
              </Notice>
            )}
            {confirming === c.ref && (
              <p role="alert">
                确定不是同一件吗？确定后，这条登记不再提示核对这个案件，也不会自动算上它，不能撤销。
              </p>
            )}
            {/* 确认时原位换成「返回」：焦点还在按钮上，连点两下也只是退回来 */}
            <div className="flex justify-end gap-2">
              <Button
                variant="outline"
                disabled={busy}
                onClick={() => setConfirming(confirming === c.ref ? null : c.ref)}
              >
                {confirming === c.ref ? '返回' : '不是同一件'}
              </Button>
              <Button
                disabled={busy}
                onClick={() => (confirming === c.ref ? onDifferent(c) : onSame(c))}
              >
                {confirming === c.ref ? '确定不是同一件' : '是同一件'}
              </Button>
            </div>
          </section>
        ))}
      </DialogContent>
    </Dialog>
  );
}
