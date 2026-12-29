// 预览页的定稿入口（#452）：现在的状态和打开定稿窗口的按钮；自愿交，不拦下载和其他操作
import { useState } from 'react';
import { FinalDraftDialog } from '@/components/cases/FinalDraftDialog';
import { Button } from '@/components/ui/button';
import { caseName } from '@/lib/case-list';
import { finalDraftView } from '@/lib/final-draft';
import type { CaseSummary } from '@/lib/types';
import { cn } from '@/lib/utils';

interface FinalDraftEntryProps {
  caseSummary: CaseSummary;
  onChanged: () => void;
}

export function FinalDraftEntry({ caseSummary, onChanged }: FinalDraftEntryProps) {
  const [open, setOpen] = useState(false);
  const view = finalDraftView(caseSummary.final_draft);
  if (!view) return null;
  return (
    <div className="mt-2 flex items-center justify-between gap-3 border-t border-border pt-4">
      <p
        className={cn('text-xs text-muted-foreground', view.tone === 'warn' && 'text-status-review')}
      >
        {view.listHint ?? '改好后可以把实际使用的 Word 交回来，帮助改进系统'}
      </p>
      <Button size="sm" variant="outline" onClick={() => setOpen(true)}>
        {view.entry}
      </Button>
      {open && (
        <FinalDraftDialog
          runId={caseSummary.run_id}
          name={caseName(caseSummary).name}
          current={caseSummary.final_draft}
          onChanged={onChanged}
          onClose={() => setOpen(false)}
        />
      )}
    </div>
  );
}
