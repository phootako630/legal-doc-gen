// 表格上方的筛选：状态、搜索文字、律师。都在所选月份之内再筛
import { Search, X } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { isNarrowed, type RegisterFilters, type StatusCount } from '@/lib/register-filter';
import { AssigneeSelect } from './AssigneeSelect';
import { StatusTabs } from './StatusTabs';

interface RegisterFilterBarProps {
  filters: RegisterFilters;
  tabs: StatusCount[];
  people: { value: string; label: string }[];
  searchRef: React.Ref<HTMLInputElement>;
  onChange: (next: Partial<RegisterFilters>) => void;
  onClear: () => void;
}

export function RegisterFilterBar(props: RegisterFilterBarProps) {
  const { filters, tabs, people, searchRef, onChange, onClear } = props;
  return (
    <div className="flex flex-wrap items-center gap-2">
      <StatusTabs tabs={tabs} value={filters.tab} onChange={(tab) => onChange({ tab })} />
      {/* 「清除筛选」出现时由搜索框让出位置，不另起一行，免得表格跳动 */}
      <div className="flex min-w-0 flex-1 basis-96 flex-wrap items-center justify-end gap-2">
        {isNarrowed(filters) && (
          <Button variant="ghost" onClick={onClear} className="text-muted-foreground">
            <X />
            清除筛选
          </Button>
        )}
        <div className="relative max-w-60 min-w-40 flex-1">
          <Search className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-muted-foreground" />
          <Input
            ref={searchRef}
            type="search"
            aria-label="搜索被告、合同编号、项目、备注"
            placeholder="被告、编号、项目、备注"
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
