// 选律师的下拉框：登记弹窗、导入比对选指派给谁，登记表按律师筛选，三处共用。空着的选项各处含义不同，由调用方给出
import type { Lawyer } from '@/lib/register';
import { cn } from '@/lib/utils';

interface AssigneeSelectProps {
  label: string;
  value: string;
  lawyers: Lawyer[];
  /** 排在 lawyers 前面的选项，如「不指派」「请选择」；登记表的筛选按名字，不按账号，全部选项都写在这里 */
  others: { value: string; label: string }[];
  onChange: (value: string) => void;
  className?: string;
}

export function AssigneeSelect(props: AssigneeSelectProps) {
  const { label, value, lawyers, others, onChange, className } = props;
  return (
    <select
      aria-label={label}
      value={value}
      onChange={(e) => onChange(e.target.value)}
      className={cn('rounded-lg border border-input bg-background px-2 text-sm', className)}
    >
      {others.map((o) => (
        <option key={o.value} value={o.value}>
          {o.label}
        </option>
      ))}
      {lawyers.map((l) => (
        <option key={l.username} value={l.username}>
          {l.name}
        </option>
      ))}
    </select>
  );
}
