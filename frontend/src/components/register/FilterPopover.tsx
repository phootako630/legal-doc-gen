// 列标题上的筛选按钮与弹出框：按文字、按日期范围、勾选多个三种；筛选着的列按钮变色
import { Popover } from '@base-ui/react/popover';
import { ListFilter } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import type { DateRange } from '@/lib/register';
import { cn } from '@/lib/utils';

interface Filter<T> {
  /** 当前的筛选条件，没有筛选为 undefined */
  value: T | undefined;
  onChange: (value: T | undefined) => void;
}

interface Option {
  value: string;
  label: string;
}

type FilterPopoverProps = { label: string } & (
  | ({ kind: 'text' } & Filter<string>)
  | ({ kind: 'date' } & Filter<DateRange>)
  | ({ kind: 'set'; options: Option[] } & Filter<string[]>)
);

export type FilterKind = FilterPopoverProps['kind'];

function DateFields({ value, onChange }: Filter<DateRange>) {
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

function SetFields({ value = [], options, onChange }: Filter<string[]> & { options: Option[] }) {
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

export function FilterPopover(props: FilterPopoverProps) {
  const { label } = props;
  const active = props.value !== undefined;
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
            {props.kind === 'text' && (
              <Input
                aria-label={`${label}包含`}
                placeholder="包含的文字"
                value={props.value ?? ''}
                onChange={(e) => props.onChange(e.target.value || undefined)}
              />
            )}
            {props.kind === 'date' && <DateFields value={props.value} onChange={props.onChange} />}
            {props.kind === 'set' && (
              <SetFields value={props.value} options={props.options} onChange={props.onChange} />
            )}
            <Button
              variant="outline"
              size="sm"
              disabled={!active}
              onClick={() => props.onChange(undefined)}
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
