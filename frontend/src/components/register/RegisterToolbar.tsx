// 起诉登记表最上方一行：左边选收到月份，右边是登记表使用说明、刷新、导入、导出、批量登记、新增
import { useRef } from 'react';
import { Download, Loader2, Plus, RefreshCw, Upload } from 'lucide-react';
import { Button } from '@/components/ui/button';
import type { Period } from '@/lib/register-filter';
import { MonthPicker } from './MonthPicker';
import { RulesPopover } from './RulesPopover';

interface RegisterToolbarProps {
  period: Period;
  currentMonth: string;
  /** 每个月收到几件 */
  counts: Map<string, number>;
  /** 现在显示几条，也就是导出几条 */
  shown: number;
  busy: boolean;
  /** 月份按钮 */
  monthRef: React.RefObject<HTMLButtonElement | null>;
  onPeriod: (period: Period) => void;
  onRefresh: () => void;
  onAdd: () => void;
  onBatch: () => void;
  onFile: (file: File) => void;
  onExport: () => void;
}

export function RegisterToolbar(props: RegisterToolbarProps) {
  const { period, currentMonth, counts, shown, busy } = props;
  const inputRef = useRef<HTMLInputElement>(null);
  const pick = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = '';
    if (file) props.onFile(file);
  };
  return (
    <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
      <MonthPicker
        period={period}
        currentMonth={currentMonth}
        counts={counts}
        triggerRef={props.monthRef}
        onChange={props.onPeriod}
      />
      <div className="flex flex-wrap items-center gap-2">
        <RulesPopover />
        <Button size="icon" variant="outline" title="刷新" aria-label="刷新" disabled={busy} onClick={props.onRefresh}>
          {busy ? <Loader2 className="animate-spin" /> : <RefreshCw />}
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
          导出 {shown} 条
        </Button>
        <Button variant="outline" onClick={props.onBatch} disabled={busy}>
          批量登记
        </Button>
        <Button onClick={props.onAdd} disabled={busy}>
          <Plus />
          新增登记
        </Button>
      </div>
    </div>
  );
}
