// 核对「请核对」的登记：左边是登记的内容，下面逐个列出可能是同一件的案件，由管理员确认是不是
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
import { formatDateTime } from '@/lib/short-time';

interface CheckDialogProps {
  entry: RegisterEntry;
  busy: boolean;
  onSame: (c: RegisterCase) => void;
  onDifferent: (c: RegisterCase) => void;
  onClose: () => void;
}

function Facts({ items }: { items: [string, string][] }) {
  return (
    <dl className="grid grid-cols-[6rem_1fr] gap-x-3 gap-y-1">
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
              ['收到邮件', entry.received_on],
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
                ['开始时间', formatDateTime(c.started_at)],
                ['生成时间', c.generated_at ? formatDateTime(c.generated_at) : '还没生成起诉状'],
              ]}
            />
            {c.counted_on && (
              <p className="rounded-md bg-amber-50 px-3 py-2 text-amber-900">
                这个案件现在算在 {entryLabel(c.counted_on.received_on, c.counted_on.note)}
                上。选「是同一件」会改算到这一条，原来那条按没有这个案件重新显示状态；选「不是同一件」，原来那条不变。
              </p>
            )}
            <div className="flex justify-end gap-2">
              <Button variant="outline" disabled={busy} onClick={() => onDifferent(c)}>
                不是同一件
              </Button>
              <Button disabled={busy} onClick={() => onSame(c)}>
                是同一件
              </Button>
            </div>
          </section>
        ))}
      </DialogContent>
    </Dialog>
  );
}
