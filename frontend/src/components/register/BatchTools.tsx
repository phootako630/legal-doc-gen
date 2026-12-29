// 批量登记弹窗里一次改几条的两项：统一的收到日期、给勾选的几条一起指派律师
import { useState } from 'react';
import { FormField } from '@/components/layout/FormField';
import { Button } from '@/components/ui/button';
import type { Lawyer } from '@/lib/register';
import { AssigneeSelect } from './AssigneeSelect';
import { DatePicker } from './DatePicker';

interface BatchToolsProps {
  day: string;
  today: string;
  lawyers: Lawyer[];
  /** 勾选了几条 */
  checked: number;
  onDay: (day: string) => void;
  /** 指派给勾选的几条 */
  onAssign: (assignee: string) => void;
}

export function BatchTools(props: BatchToolsProps) {
  const { day, today, lawyers, checked, onDay, onAssign } = props;
  const [assignee, setAssignee] = useState('');
  return (
    <div className="flex flex-wrap items-start gap-x-6 gap-y-3">
      <FormField
        label="统一的收到邮件日期"
        labelId="batch-received-on"
        hint="单独改过日期的几条不会跟着变。"
        className="w-64"
      >
        <DatePicker labelledBy="batch-received-on" value={day} today={today} onChange={onDay} />
      </FormField>
      <FormField
        label="一起指派律师"
        labelId="batch-assignee"
        hint="先在下面勾选几条，再选律师、点「指派」。"
      >
        <div className="flex gap-2">
          <AssigneeSelect
            label="一起指派给哪位律师"
            value={assignee}
            lawyers={lawyers}
            others={[{ value: '', label: '请选择律师' }]}
            onChange={setAssignee}
            className="h-9 w-48"
          />
          <Button
            type="button"
            variant="outline"
            className="h-9"
            disabled={checked === 0 || !assignee}
            onClick={() => onAssign(assignee)}
          >
            指派{checked > 0 && `勾选的 ${checked} 条`}
          </Button>
        </div>
      </FormField>
    </div>
  );
}
