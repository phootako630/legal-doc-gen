// 选一天的日期：点开日历选，不能选今天以后的。值是 2026-12-23，没选是空字符串
import { useState } from 'react';
import { CalendarDays } from 'lucide-react';
import { zhCN } from 'react-day-picker/locale';
import { Button } from '@/components/ui/button';
import { Calendar } from '@/components/ui/calendar';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import { fromLocalDate, toLocalDate, weekday } from '@/lib/short-time';

interface DatePickerProps {
  /** 指向说明这是什么日期的文字 */
  labelledBy: string;
  value: string;
  /** 能选的最后一天，也是日历上标出的今天 */
  today: string;
  onChange: (day: string) => void;
}

export function DatePicker({ labelledBy, value, today, onChange }: DatePickerProps) {
  const [open, setOpen] = useState(false);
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
            {value} {weekday(value)}
          </span>
        ) : (
          <span className="text-muted-foreground">请选择日期</span>
        )}
        <CalendarDays className="text-muted-foreground" />
      </PopoverTrigger>
      <PopoverContent align="start" className="w-auto p-1">
        <Calendar
          mode="single"
          required
          locale={zhCN}
          captionLayout="dropdown"
          className="[--cell-size:--spacing(9)]"
          startMonth={new Date(last.getFullYear() - 3, 0)}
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
