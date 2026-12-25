// 要管理员处理、但所选月份里可能看不到的：以前月份没完成的、指派给已停用账号的。合成一条，点了只看这些
import { TriangleAlert } from 'lucide-react';
import type { Period } from '@/lib/register-filter';

interface RegisterRemindersProps {
  /** 本月以前收到、还没完成的件数 */
  earlier: number;
  /** 没完成、却指派给了已停用账号的件数 */
  reassign: number;
  onShow: (period: Period) => void;
}

function Item({ text, action, onClick }: { text: string; action: string; onClick: () => void }) {
  return (
    <span className="flex items-center gap-2">
      {text}
      <button type="button" onClick={onClick} className="shrink-0 font-medium underline underline-offset-2">
        {action}
      </button>
    </span>
  );
}

export function RegisterReminders({ earlier, reassign, onShow }: RegisterRemindersProps) {
  if (!earlier && !reassign) return null;
  return (
    <div className="flex items-start gap-3 rounded-lg border border-status-review-border bg-status-review-bg px-4 py-2 text-sm">
      <TriangleAlert className="mt-1 size-4 shrink-0 text-status-review" />
      <div className="flex flex-wrap items-center gap-x-6 gap-y-1">
        {earlier > 0 && (
          <Item
            text={`以前月份还有 ${earlier} 件没完成`}
            action="查看"
            onClick={() => onShow({ kind: 'earlier' })}
          />
        )}
        {reassign > 0 && (
          <Item
            text={`${reassign} 条没完成的登记指派给了已停用的账号`}
            action="去改派"
            onClick={() => onShow({ kind: 'reassign' })}
          />
        )}
      </div>
    </div>
  );
}
