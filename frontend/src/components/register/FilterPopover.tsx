// 列标题上的筛选按钮与弹出框：按文字、按日期范围、勾选多个三种；筛选着的列按钮变色
import { Popover } from '@base-ui/react/popover';
import { ListFilter } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import type { DateRange } from '@/lib/register';
import { cn } from '@/lib/utils';

export type FilterKind = 'text' | 'date' | 'set';

interface FilterPopoverProps {
  label: string;
  kind: FilterKind;
  /** 当前的筛选条件，没有筛选为 undefined */
  value: unknown;
  onChange: (value: unknown) => void;
  /** 可勾选的项（kind 为 set 时） */
  options?: { value: string; label: string }[];
}

function DateFields({ value, onChange }: { value?: DateRange; onChange: (v: unknown) => void }) {
  const set = (change: DateRange) => {
    const next = { ...value, ...change };
    onChange(next.from || next.to ? next : undefined);
  };
  return (
    <div className="space-y-2">
      <label className="flex items-center gap-2">
        从
        <Input type="date" value={value?.from ?? ''} onChange={(e) => set({ from: e.target.value })} />
      </label>
      <label className="flex items-center gap-2">
        到
        <Input type="date" value={value?.to ?? ''} onChange={(e) => set({ to: e.target.value })} />
      </label>
    </div>
  );
}

function SetFields({ value = [], options = [], onChange }: {
  value?: string[];
  options?: FilterPopoverProps['options'];
  onChange: (v: unknown) => void;
}) {
  const toggle = (item: string) => {
    const next = value.includes(item) ? value.filter((v) => v !== item) : [...value, item];
    onChange(next.length ? next : undefined);
  };
  return (
    <div className="max-h-64 space-y-1 overflow-y-auto">
      {options.map((o) => (
        <label key={o.value} className="flex cursor-pointer items-center gap-2 rounded px-1 py-0.5 hover:bg-muted">
          <input
            type="checkbox"
            checked={value.includes(o.value)}
            onChange={() => toggle(o.value)}
            className="h-3.5 w-3.5 accent-primary"
          />
          {o.label}
        </label>
      ))}
    </div>
  );
}

export function FilterPopover({ label, kind, value, onChange, options }: FilterPopoverProps) {
  const active = value !== undefined;
  return (
    <Popover.Root>
      <Popover.Trigger
        aria-label={active ? `筛选${label}（已筛选）` : `筛选${label}`}
        className={cn(
          'rounded p-1 transition-colors hover:bg-muted',
          active ? 'bg-primary/10 text-primary' : 'text-muted-foreground/70',
        )}
      >
        <ListFilter className="h-3.5 w-3.5" />
      </Popover.Trigger>
      <Popover.Portal>
        <Popover.Positioner sideOffset={4} align="start" className="z-50">
          <Popover.Popup className="w-60 space-y-3 rounded-lg bg-popover p-3 text-sm text-popover-foreground shadow-md ring-1 ring-foreground/10 outline-none">
            <Popover.Title className="text-xs font-semibold text-muted-foreground">
              筛选{label}
            </Popover.Title>
            {kind === 'text' && (
              <Input
                aria-label={`${label}包含`}
                placeholder="包含的文字"
                value={(value as string | undefined) ?? ''}
                onChange={(e) => onChange(e.target.value || undefined)}
              />
            )}
            {kind === 'date' && <DateFields value={value as DateRange | undefined} onChange={onChange} />}
            {kind === 'set' && (
              <SetFields value={value as string[] | undefined} options={options} onChange={onChange} />
            )}
            <Button
              variant="outline"
              size="sm"
              disabled={!active}
              onClick={() => onChange(undefined)}
              className="w-full"
            >
              清除筛选
            </Button>
          </Popover.Popup>
        </Popover.Positioner>
      </Popover.Portal>
    </Popover.Root>
  );
}
