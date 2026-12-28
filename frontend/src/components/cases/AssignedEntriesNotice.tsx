// 上传页提醒：管理员分来的起诉要求还有几件没开始，点开到「我的案件」；读取失败不打扰
import { ClipboardList } from 'lucide-react';
import { Notice } from '@/components/layout/Notice';
import { Button } from '@/components/ui/button';
import { waitingCount, type MyEntry } from '@/lib/my-entries';
import { OVERDUE_DAYS } from '@/lib/register';

interface AssignedEntriesNoticeProps {
  entries: MyEntry[];
  onOpen: () => void;
}

export function AssignedEntriesNotice({ entries, onOpen }: AssignedEntriesNoticeProps) {
  const { count, overdue } = waitingCount(entries);
  if (count === 0) return null;
  return (
    <Notice
      role="note"
      icon={<ClipboardList className="size-4" />}
      action={
        <Button size="sm" variant="outline" onClick={onOpen}>
          查看起诉要求
        </Button>
      }
    >
      <p className="font-medium">
        有 {count} 件分给您的起诉要求还没开始
        {overdue > 0 && `，其中 ${overdue} 件收到超过 ${OVERDUE_DAYS} 天`}
      </p>
    </Notice>
  );
}
