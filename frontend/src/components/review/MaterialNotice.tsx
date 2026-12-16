// 材料页上方的提示条（#254）：原文未找到的待核实字段跳到模型出处写的页时，提示律师这一页没找到这个值、请核对。
import type { ReactNode } from 'react';
import { Info } from 'lucide-react';

export default function MaterialNotice({ notice, children }: { notice?: string; children: ReactNode }) {
  if (!notice) return children;
  return (
    <div className="flex h-full min-h-0 flex-col gap-2">
      <p
        role="note"
        className="flex items-center gap-2 rounded-md border border-status-review-border bg-status-review-bg px-3 py-2 text-sm text-status-review"
      >
        <Info className="h-4 w-4 shrink-0" />
        {notice}
      </p>
      <div className="min-h-0 flex-1">{children}</div>
    </div>
  );
}
