// 离开当前内容会丢东西时的确认弹窗：选好的材料还没分析，或有修改没存上
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { Button } from '@/components/ui/button';
import type { LeavePrompt, LeaveReason } from '@/hooks/useLeaveGuard';

const TEXT: Record<LeaveReason, { title: string; body: string }> = {
  upload: {
    title: '材料还没开始分析，确定离开？',
    body: '离开后，已选好的材料需要重新选择、重新上传。',
  },
  edits: {
    title: '有修改没存上，确定离开？',
    body: '可能是网络不稳，系统还在自动重试。现在离开，没存上的修改会丢失。',
  },
};

export function LeaveDialog({ prompt }: { prompt: LeavePrompt | null }) {
  if (!prompt) return null;
  const { title, body } = TEXT[prompt.reason];
  return (
    <Dialog open onOpenChange={(open) => !open && prompt.answer(false)}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
          <DialogDescription>{body}</DialogDescription>
        </DialogHeader>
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
