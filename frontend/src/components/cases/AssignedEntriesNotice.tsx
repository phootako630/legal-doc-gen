// 上传页提醒：管理员分来的起诉要求还有几件没开始，点开到「我的案件」；读取失败不打扰
import { ClipboardList } from 'lucide-react';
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
    <div className="mb-6 flex items-center gap-3 rounded-lg border border-amber-200 bg-amber-50 px-4 py-3">
      <ClipboardList className="h-5 w-5 shrink-0 text-amber-600" />
      <p className="flex-1 text-sm font-medium text-amber-900">
        有 {count} 件分给您的起诉要求还没开始
        {overdue > 0 && `，其中 ${overdue} 件收到超过 ${OVERDUE_DAYS} 天`}
      </p>
      <Button size="sm" variant="outline" onClick={onOpen}>
        查看起诉要求
      </Button>
    </div>
  );
}
