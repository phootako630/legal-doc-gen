// 表格上方的筛选：状态、搜索文字、律师。都在所选月份之内再筛
import { useRef } from 'react';
import { Search, X } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { isNarrowed, type RegisterFilters, type StatusTab } from '@/lib/register-filter';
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
  const search = useRef<HTMLInputElement>(null);
  const clear = () => {
    onClear();
    // 按钮随即消失，焦点要有去处
    search.current?.focus();
  };
  return (
    <div className="flex flex-wrap items-center gap-2">
      <StatusTabs tabs={tabs} value={filters.tab} onChange={(tab) => onChange({ tab })} />
      {/* 「清除筛选」出现时由搜索框让出位置，不另起一行，免得表格跳动 */}
      <div className="flex min-w-0 flex-1 basis-96 flex-wrap items-center justify-end gap-2">
        {isNarrowed(filters) && (
          <Button variant="ghost" onClick={clear} className="text-muted-foreground">
            <X />
            清除筛选
          </Button>
        )}
        <div className="relative max-w-60 min-w-40 flex-1">
          <Search className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-muted-foreground" />
          <Input
            ref={search}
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
          onChange={(person) => onChange({ person })}
          className="h-9 w-36 bg-card"
        />
      </div>
    </div>
  );
}
