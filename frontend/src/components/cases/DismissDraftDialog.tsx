// 把一个到期案件从「待补传定稿」里去掉之前的确认（#453）：去掉后页面上没有恢复的办法，先说清楚
import { useState } from 'react';
import { Loader2 } from 'lucide-react';
import { Button } from '@/components/ui/button';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { dismissPendingDraft } from '@/lib/final-draft-api';
import { messageOf } from '@/lib/request';

interface DismissDraftDialogProps {
  runId: string;
  name: string;
  /** 去掉后，重新读取列表 */
  onDismissed: () => Promise<void>;
  onClose: () => void;
}

export function DismissDraftDialog({ runId, name, onDismissed, onClose }: DismissDraftDialogProps) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const dismiss = async () => {
    setBusy(true);
    setError(null);
    try {
      await dismissPendingDraft(runId);
      await onDismissed();
      onClose();
    } catch (err) {
      setError(messageOf(err));
      setBusy(false);
    }
  };

  return (
    <Dialog open onOpenChange={(open) => !open && !busy && onClose()}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>从列表去掉：{name}</DialogTitle>
          <DialogDescription>
            去掉后不能恢复，这个案件也不能再从页面上补传定稿。
          </DialogDescription>
        </DialogHeader>
        {error && (
          <p role="alert" className="text-sm text-destructive">
            {error}
          </p>
        )}
        <DialogFooter>
          <Button variant="outline" disabled={busy} onClick={onClose}>
            取消
          </Button>
          <Button variant="destructive" disabled={busy} onClick={() => void dismiss()}>
            {busy && <Loader2 className="animate-spin" />}
            去掉
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
