// 选看哪几个月收到的登记：左边快捷选项，右边按年翻的十二个月，每个月写着收到几件；点两个月可以看一段时间
import { useRef, useState } from 'react';
import { ChevronDown, ChevronLeft, ChevronRight } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Popover, PopoverContent, PopoverTitle, PopoverTrigger } from '@/components/ui/popover';
import {
  monthsBetween,
  oneMonth,
  periodLabel,
  periodPresets,
  samePeriod,
  shiftMonth,
  singleMonth,
  type Period,
} from '@/lib/register-filter';
import { cn } from '@/lib/utils';

interface MonthPickerProps {
  period: Period;
  /** 2026-12；之后的月份不能选 */
  currentMonth: string;
  /** 每个月收到几件 */
  counts: Map<string, number>;
  onChange: (period: Period) => void;
}

function MonthGrid({ year, period, currentMonth, counts, onPick }: Omit<MonthPickerProps, 'onChange'> & {
  year: number;
  onPick: (month: string) => void;
}) {
  const [from, to] = period.kind === 'months' ? [period.from, period.to] : ['', ''];
  return (
    <div className="grid grid-cols-3 gap-1">
      {Array.from({ length: 12 }, (_, i) => {
        const month = `${year}-${String(i + 1).padStart(2, '0')}`;
        const count = counts.get(month) ?? 0;
        const edge = month === from || month === to;
        const inside = month > from && month < to;
        const future = month > currentMonth;
        return (
          <button
            key={month}
            type="button"
            disabled={future}
            aria-pressed={edge || inside}
            aria-label={`${year}年${i + 1}月${future ? '' : `，收到 ${count} 件`}`}
            onClick={() => onPick(month)}
            className={cn(
              'flex h-14 w-20 flex-col items-center justify-center rounded-md text-sm transition-colors outline-none',
              'hover:bg-muted focus-visible:ring-3 focus-visible:ring-ring/50 disabled:pointer-events-none disabled:opacity-40',
              month === currentMonth && 'ring-1 ring-border',
              inside && 'bg-accent',
              edge && 'bg-primary text-primary-foreground hover:bg-primary/90',
            )}
          >
            {i + 1}月
            {!future && (
              <span className={cn('text-xs', !edge && 'text-muted-foreground')}>
                {count ? `${count} 件` : '没有'}
              </span>
            )}
          </button>
        );
      })}
    </div>
  );
}

/** 前后翻一个月。到头时仍能停住焦点：连着按到本月，焦点不会丢 */
function Step({ label, disabled, onClick, children }: {
  label: string;
  disabled: boolean;
  onClick: () => void;
  children: React.ReactNode;
}) {
  return (
    <Button
      size="icon"
      variant="ghost"
      aria-label={label}
      disabled={disabled}
      focusableWhenDisabled
      onClick={onClick}
      className="aria-disabled:pointer-events-none aria-disabled:opacity-50"
    >
      {children}
    </Button>
  );
}

export function MonthPicker({ period, currentMonth, counts, onChange }: MonthPickerProps) {
  const [open, setOpen] = useState(false);
  const [year, setYear] = useState(0);
  /** 这次打开后先点的那个月：再点一个就是一段时间 */
  const [first, setFirst] = useState<string | null>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const thisYear = Number(currentMonth.slice(0, 4));
  const single = singleMonth(period);

  const toggle = (next: boolean) => {
    setOpen(next);
    setFirst(null);
    setYear(period.kind === 'months' ? Number(period.to.slice(0, 4)) : thisYear);
  };
  const pick = (month: string) => {
    onChange(first ? monthsBetween(first, month) : oneMonth(month));
    if (first) setOpen(false);
    else setFirst(month);
  };
  const step = (n: number) => single && onChange(oneMonth(shiftMonth(single, n)));
  const backToCurrent = () => {
    onChange(oneMonth(currentMonth));
    // 按钮随即消失，焦点要有去处
    trigger.current?.focus();
  };

  return (
    <div className="flex flex-wrap items-center gap-1">
      <Step label="上一个月" disabled={!single} onClick={() => step(-1)}>
        <ChevronLeft />
      </Step>
      <Popover open={open} onOpenChange={toggle}>
        <PopoverTrigger
          ref={trigger}
          aria-label={`选收到月份，现在看的是${periodLabel(period)}`}
          render={<Button variant="ghost" className="h-9 px-2 text-xl font-semibold" />}
        >
          {periodLabel(period)}
          <ChevronDown className="text-muted-foreground" />
        </PopoverTrigger>
        <PopoverContent align="start" className="w-auto max-w-[calc(100vw-2rem)] flex-row flex-wrap gap-3 p-3">
          <PopoverTitle className="sr-only">收到月份</PopoverTitle>
          <div className="flex w-28 flex-col gap-0.5 border-r border-border pr-3">
            {periodPresets(currentMonth).map((p) => (
              <Button
                key={p.label}
                variant={samePeriod(p.period, period) ? 'secondary' : 'ghost'}
                aria-pressed={samePeriod(p.period, period)}
                className="justify-start"
                onClick={() => {
                  onChange(p.period);
                  setOpen(false);
                }}
              >
                {p.label}
              </Button>
            ))}
          </div>
          <div className="space-y-2">
            <div className="flex items-center justify-between">
              <Button size="icon-sm" variant="ghost" aria-label="上一年" onClick={() => setYear(year - 1)}>
                <ChevronLeft />
              </Button>
              <span aria-live="polite" className="font-medium tabular-nums">{year}年</span>
              <Button
                size="icon-sm"
                variant="ghost"
                aria-label="下一年"
                disabled={year >= thisYear}
                onClick={() => setYear(year + 1)}
              >
                <ChevronRight />
              </Button>
            </div>
            <MonthGrid {...{ year, period, currentMonth, counts }} onPick={pick} />
            <p aria-live="polite" className="text-xs text-muted-foreground">
              {first ? '再点一个月，看这两个月之间收到的' : '点一个月看当月，再点一个看一段时间'}
            </p>
          </div>
        </PopoverContent>
      </Popover>
      <Step
        label="下一个月"
        disabled={!single || single >= currentMonth}
        onClick={() => step(1)}
      >
        <ChevronRight />
      </Step>
      {!samePeriod(period, oneMonth(currentMonth)) && (
        <Button size="sm" variant="outline" onClick={backToCurrent}>
          回到本月
        </Button>
      )}
    </div>
  );
}
