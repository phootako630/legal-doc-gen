// 起诉登记表上方：选月份、看全部、以前月份没完成、要改派的提示，以及新增、导入、导出
import { useRef } from 'react';
import { Download, Loader2, Plus, Upload } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';

interface RegisterToolbarProps {
  /** 正在看的月份（2026-12）；日期范围不是一整个月时为空 */
  month: string;
  currentMonth: string;
  /** 本月以前收到、还没完成的件数 */
  earlier: number;
  /** 没完成、却指派给了已停用账号的件数 */
  reassign: number;
  shown: number;
  total: number;
  filtered: boolean;
  busy: boolean;
  onMonth: (month: string) => void;
  onCurrentMonth: () => void;
  onEarlier: () => void;
  onReassign: () => void;
  onAll: () => void;
  onAdd: () => void;
  onFile: (file: File) => void;
  onExport: () => void;
}

function Reminder({ text, onView }: { text: string; onView: () => void }) {
  return (
    <p className="flex items-center gap-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-900">
      {text}
      <button type="button" onClick={onView} className="font-medium underline underline-offset-2">
        查看
      </button>
    </p>
  );
}

export function RegisterToolbar(props: RegisterToolbarProps) {
  const { month, currentMonth, earlier, reassign, shown, total, filtered, busy } = props;
  const inputRef = useRef<HTMLInputElement>(null);
  const pick = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = '';
    if (file) props.onFile(file);
  };
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <Button onClick={props.onAdd} disabled={busy}>
          <Plus />
          新增登记
        </Button>
        <Button variant="outline" onClick={() => inputRef.current?.click()} disabled={busy}>
          {busy ? <Loader2 className="animate-spin" /> : <Upload />}
          导入 Excel
        </Button>
        <input
          ref={inputRef}
          type="file"
          accept=".xls,.xlsx"
          aria-label="选择要导入的登记表"
          className="hidden"
          onChange={pick}
        />
        <Button variant="outline" onClick={props.onExport} disabled={busy || shown === 0}>
          <Download />
          导出 Excel（{shown} 条）
        </Button>
      </div>

      {earlier > 0 && (
        <Reminder text={`以前月份还有 ${earlier} 件没完成`} onView={props.onEarlier} />
      )}
      {reassign > 0 && (
        <Reminder
          text={`有 ${reassign} 条没完成的登记指派给了已停用的账号，请改派`}
          onView={props.onReassign}
        />
      )}

      <div className="flex flex-wrap items-center gap-2 text-sm">
        <label className="flex items-center gap-2">
          收到月份
          <Input
            type="month"
            max={currentMonth}
            value={month}
            onChange={(e) => props.onMonth(e.target.value)}
            className="w-40"
          />
        </label>
        <Button size="sm" variant="outline" onClick={props.onCurrentMonth}>
          本月
        </Button>
        <Button size="sm" variant="outline" disabled={!filtered} onClick={props.onAll}>
          清除筛选，看全部
        </Button>
        <span className="ml-auto text-muted-foreground">
          显示 {shown} 条，共 {total} 条
        </span>
      </div>
    </div>
  );
}
