// 选一天的日期：点开日历选，不能选今天以后的。值是 2026-12-23，没选是空字符串
import { useEffect, useRef, useState } from 'react';
import { CalendarDays } from 'lucide-react';
import { zhCN } from 'react-day-picker/locale';
import { Button } from '@/components/ui/button';
import { Calendar, CalendarDayButton } from '@/components/ui/calendar';
import { Popover, PopoverContent, PopoverTitle, PopoverTrigger } from '@/components/ui/popover';
import { fromLocalDate, shortDay, toLocalDate, weekday } from '@/lib/short-time';

/** 日历从 2000 年 1 月开始，与后端 register_store 的 _validate 允许的最早年份一致 */
const FIRST_MONTH = new Date(2000, 0);

interface DatePickerProps {
  /** 指向说明这是什么日期的文字 */
  labelledBy: string;
  value: string;
  /** 能选的最后一天，也是日历上标出的今天 */
  today: string;
  onChange: (day: string) => void;
}

/** 方向键换到哪天，焦点就到哪天。生成的 CalendarDayButton 没把 ref 接到按钮上，焦点不会动，在这里补上 */
function DayButton(props: React.ComponentProps<typeof CalendarDayButton>) {
  const wrapper = useRef<HTMLDivElement>(null);
  const { focused } = props.modifiers;
  useEffect(() => {
    if (focused) wrapper.current?.querySelector('button')?.focus();
  }, [focused]);
  return (
    <div ref={wrapper} className="contents">
      <CalendarDayButton {...props} />
    </div>
  );
}

export function DatePicker({ labelledBy, value, today, onChange }: DatePickerProps) {
  const [open, setOpen] = useState(false);
  const popup = useRef<HTMLDivElement>(null);
  const last = toLocalDate(today);
  const selected = value ? toLocalDate(value) : undefined;
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger
        id={`${labelledBy}-value`}
        aria-labelledby={`${labelledBy} ${labelledBy}-value`}
        render={<Button type="button" variant="outline" className="h-9 w-full justify-between font-normal" />}
      >
        {value ? (
          <span className="tabular-nums">
            {shortDay(value, today)} {weekday(value)}
          </span>
        ) : (
          <span className="text-muted-foreground">请选择日期</span>
        )}
        <CalendarDays className="text-muted-foreground" />
      </PopoverTrigger>
      <PopoverContent
        ref={popup}
        align="start"
        className="w-auto p-1"
        // 打开就停在选中的那天（没选是今天），不停在「上个月」按钮上；日历里只有那天的 tabindex 是 0
        initialFocus={() => popup.current?.querySelector<HTMLElement>('td button[tabindex="0"]')}
      >
        <PopoverTitle className="sr-only">选择日期</PopoverTitle>
        <Calendar
          mode="single"
          required
          locale={zhCN}
          components={{ DayButton }}
          captionLayout="dropdown"
          className="[--cell-size:--spacing(9)]"
          startMonth={FIRST_MONTH}
          endMonth={last}
          today={last}
          disabled={{ after: last }}
          defaultMonth={selected ?? last}
          selected={selected}
          onSelect={(day) => {
            onChange(fromLocalDate(day));
            setOpen(false);
          }}
        />
      </PopoverContent>
    </Popover>
  );
}
