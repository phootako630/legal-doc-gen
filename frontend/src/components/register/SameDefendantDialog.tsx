// 同一被告的几条登记（#439），只给管理员看：没完成的、已完成的分开列，归不同律师的写明，可以跳到其中一条
import { useRef } from 'react';
import { Button } from '@/components/ui/button';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { personLines, STATUS_LABEL, type RegisterEntry } from '@/lib/register';
import { differentLawyers, type SameDefendant } from '@/lib/same-defendant';
import { shortDay } from '@/lib/short-time';
import { StatusBadge } from './EntryCells';

interface SameDefendantDialogProps {
  entry: RegisterEntry;
  others: SameDefendant<RegisterEntry>;
  today: string;
  /** 在表格里定位到这一条，并关掉弹窗 */
  onShow: (entry: RegisterEntry) => void;
  onClose: () => void;
}

interface EntryListProps {
  title: string;
  entries: RegisterEntry[];
  /** 从哪一条点开的，不用再跳过去 */
  current: string;
  today: string;
  onShow: (entry: RegisterEntry) => void;
}

function EntryList({ title, entries, current, today, onShow }: EntryListProps) {
  return (
    <section className="space-y-1.5">
      <h3 className="font-medium">{title}</h3>
      <ul className="divide-y divide-border rounded-lg border border-border">
        {entries.map((e) => {
          const person = personLines(e, today);
          return (
            <li key={e.id} className="flex items-center gap-3 px-3 py-2">
              <div className="min-w-0 flex-1 space-y-0.5">
                <p className="flex flex-wrap items-center gap-x-2 gap-y-1 break-all tabular-nums">
                  {e.contract_no}
                  <StatusBadge status={e.status} label={STATUS_LABEL[e.status]} />
                </p>
                <p className="text-xs text-muted-foreground">
                  {shortDay(e.received_on, today)}收到邮件 ·{' '}
                  {person ? `${person.name}（${person.detail}）` : '没指派'}
                </p>
              </div>
              {e.id === current ? (
                <span className="text-xs text-muted-foreground">当前这条</span>
              ) : (
                <Button
                  size="sm"
                  variant="outline"
                  onClick={() => onShow(e)}
                  aria-label={`查看：${e.contract_no}，${e.received_on} 收到`}
                >
                  查看
                </Button>
              )}
            </li>
          );
        })}
      </ul>
    </section>
  );
}

export function SameDefendantDialog(props: SameDefendantDialogProps) {
  const { entry, others, today, onShow, onClose } = props;
  const unfinished = [entry, ...others.unfinished];
  const lawyers = differentLawyers(unfinished);
  // 跳到别的行时，焦点由那一行接，不回到点开弹窗的按钮
  const leaving = useRef(false);
  const list = {
    current: entry.id,
    today,
    onShow: (e: RegisterEntry) => {
      leaving.current = true;
      onShow(e);
    },
  };
  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent
        className="max-h-[85vh] overflow-y-auto sm:max-w-xl"
        finalFocus={() => !leaving.current}
      >
        <DialogHeader>
          <DialogTitle>同一被告的登记</DialogTitle>
          <DialogDescription>
            {entry.defendant}有 {unfinished.length} 条没完成的登记，可能需要合并起诉，请律师确认。
          </DialogDescription>
        </DialogHeader>
        {lawyers.length > 0 && (
          <p className="rounded-lg border border-status-review-border bg-status-review-bg px-3 py-2">
            没完成的几条归不同的律师：{lawyers.join('、')}。
          </p>
        )}
        <EntryList title="没完成的" entries={unfinished} {...list} />
        {others.finished.length > 0 && (
          <EntryList title="已完成的" entries={others.finished} {...list} />
        )}
      </DialogContent>
    </Dialog>
  );
}
