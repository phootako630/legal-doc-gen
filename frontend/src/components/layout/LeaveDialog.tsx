// 离开当前内容会丢东西时的确认弹窗：选好或补充的材料还没分析、有修改没存上，或在别处改过、有内容没生效（逐项列出）
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { Button } from '@/components/ui/button';
import { LostList } from '@/components/cases/LostList';
import type { LeaveLoss, LeavePrompt } from '@/hooks/useLeaveGuard';

const TEXT: Record<LeaveLoss['reason'], { title: string; body: string }> = {
  upload: {
    title: '材料还没开始分析，确定离开？',
    body: '离开后，已选好的材料需要重新选择、重新上传。',
  },
  supplement: {
    title: '补充的材料还没重新分析，确定离开？',
    body: '离开后，案件还是原来的样子：新选的文件要重新选择、重新上传，去掉的材料、改过的类型要重新改。',
  },
  edits: {
    title: '有修改没存上，确定离开？',
    body: '可能是网络不稳，系统还在自动重试。现在离开，没存上的修改会丢失。',
  },
  lost: {
    title: '有内容没有生效，确定离开？',
    body: '这个案件在别处改过或回答过，您填写的下面这些内容没有生效。离开后不再显示，需要的话请先留下来重新填写：',
  },
};

export function LeaveDialog({ prompt }: { prompt: LeavePrompt | null }) {
  if (!prompt) return null;
  const { loss } = prompt;
  const { title, body } = TEXT[loss.reason];
  return (
    <Dialog open onOpenChange={(open) => !open && prompt.answer(false)}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
          <DialogDescription>{body}</DialogDescription>
        </DialogHeader>
        {loss.reason === 'lost' && (
          <div className="max-h-60 overflow-y-auto text-sm">
            {loss.notices.map((n) => (
              <LostList key={n.kind} notice={n} />
            ))}
          </div>
        )}
        <DialogFooter>
          <Button variant="outline" onClick={() => prompt.answer(false)}>
            留在这里
          </Button>
          <Button variant="destructive" onClick={() => prompt.answer(true)}>
            仍要离开
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
