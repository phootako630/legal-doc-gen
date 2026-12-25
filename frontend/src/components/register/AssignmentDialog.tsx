// 一条登记先后指派给过谁、什么时候、谁改的（#438），只给管理员看
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { assignmentText, type RegisterEntry } from '@/lib/register';
import { shortTime } from '@/lib/short-time';

interface AssignmentDialogProps {
  entry: RegisterEntry;
  today: string;
  onClose: () => void;
}

export function AssignmentDialog({ entry, today, onClose }: AssignmentDialogProps) {
  const { defendant, contract_no, assignments } = entry;
  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>指派记录</DialogTitle>
          <DialogDescription>
            {defendant}，合同编号 {contract_no}
          </DialogDescription>
        </DialogHeader>
        <ol className="max-h-80 divide-y divide-border overflow-y-auto rounded-lg border border-border">
          {assignments.map((a, i) => (
            <li key={i} className="px-3 py-2">
              <p className="break-words">{assignmentText(a)}</p>
              <p className="text-xs text-muted-foreground tabular-nums">
                {shortTime(a.at, today)}
                {a.by && `，${a.by} 操作`}
              </p>
            </li>
          ))}
        </ol>
        {assignments[0]?.before && (
          <p className="text-xs text-muted-foreground">更早的指派没有留下记录。</p>
        )}
      </DialogContent>
    </Dialog>
  );
}
