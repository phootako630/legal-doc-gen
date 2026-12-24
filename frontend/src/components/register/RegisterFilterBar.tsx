// 表格上方的筛选：状态、搜索文字、律师。都在所选月份之内再筛
import { Search, X } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { ANYONE, isNarrowed, type RegisterFilters, type StatusTab } from '@/lib/register-filter';
import { AssigneeSelect } from './AssigneeSelect';
import { StatusTabs } from './StatusTabs';

interface RegisterFilterBarProps {
  filters: RegisterFilters;
  tabs: { key: StatusTab; label: string; count: number }[];
  people: { value: string; label: string }[];
  onChange: (next: Partial<RegisterFilters>) => void;
  onClear: () => void;
}

export function RegisterFilterBar({ filters, tabs, people, onChange, onClear }: RegisterFilterBarProps) {
  return (
    <div className="flex flex-wrap items-center gap-2">
      <StatusTabs tabs={tabs} value={filters.tab} onChange={(tab) => onChange({ tab })} />
      <div className="ml-auto flex min-w-0 flex-wrap items-center gap-2">
        {isNarrowed(filters) && (
          <Button variant="ghost" onClick={onClear} className="text-muted-foreground">
            <X />
            清除筛选
          </Button>
        )}
        <div className="relative w-60 max-w-full">
          <Search className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-muted-foreground" />
          <Input
            type="search"
            aria-label="搜索被告、合同编号、项目、备注"
            placeholder="搜索被告、合同编号、备注"
            value={filters.query}
            onChange={(e) => onChange({ query: e.target.value })}
            className="h-9 w-full bg-card pl-8"
          />
        </div>
        <AssigneeSelect
          label="按律师筛选"
          value={filters.person}
          lawyers={[]}
          others={people}
          onChange={(person) => onChange({ person: person || ANYONE })}
          className="h-9 w-40 max-w-full bg-card"
        />
      </div>
    </div>
  );
}
