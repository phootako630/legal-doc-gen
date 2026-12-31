// 提醒面板「缺失」下的清单：是哪几栏、为什么留空（#422）。原因相同的几栏并成一条；原因长的先露两行，点「展开」看全文
import { useState } from 'react';
import { NoticeLink } from '@/components/layout/Notice';
import { useClamped } from '@/hooks/useClamped';
import { groupMissingNotes, type MissingGroup, type MissingNote } from '@/lib/complaint-marks';
import { cn } from '@/lib/utils';

function MissingItem({ labels, reason }: MissingGroup) {
  // null：还没点过。点过一次按钮就一直留着：收起时撤掉再装回，键盘焦点会丢、列表会跳
  const [open, setOpen] = useState<boolean | null>(null);
  const { ref, clamped } = useClamped<HTMLParagraphElement>();
  const name = labels.join('、');

  return (
    <li className="flex flex-col items-start gap-0.5 px-3 py-2 [overflow-wrap:anywhere]">
      <p className="text-sm font-medium">{name}</p>
      <p ref={ref} className={cn('text-xs text-muted-foreground', !open && 'line-clamp-2')}>
        {reason}
      </p>
      {(clamped || open !== null) && (
        <NoticeLink
          className="text-xs"
          aria-expanded={open ?? false}
          onClick={() => setOpen(!open)}
        >
          {open ? '收起' : '展开'}
          <span className="sr-only">「{name}」留空的原因</span>
        </NoticeLink>
      )}
    </li>
  );
}

/** 条目多时在框内滚动；右侧面板吸顶时按窗口高度减去面板其余部分留高，不把下面的说明顶出屏幕。同一栏在正文出现几次只列一条，所以注明是几栏 */
export function MissingList({ notes }: { notes: MissingNote[] }) {
  return (
    <div className="flex flex-col gap-1 pb-3">
      <p className="text-xs text-muted-foreground">共涉及 {notes.length} 栏：</p>
      <ul
        tabIndex={0}
        aria-label="缺失的栏目与原因"
        className="max-h-[40vh] divide-y overflow-y-auto rounded-lg border focus-visible:outline-none focus-visible:ring-3 focus-visible:ring-ring/50 lg:max-h-[max(8rem,calc(100vh-36rem))]"
      >
        {groupMissingNotes(notes).map((g) => (
          <MissingItem key={g.reason} {...g} />
        ))}
      </ul>
    </div>
  );
}
