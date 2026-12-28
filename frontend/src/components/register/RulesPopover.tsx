// 「登记表使用说明」：起诉登记表的状态怎么来、标红和自动删除的规则，点开才看
import { Info } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Popover, PopoverContent, PopoverTitle, PopoverTrigger } from '@/components/ui/popover';
import { OVERDUE_DAYS, REGISTER_RETENTION_DAYS } from '@/lib/register';

const RULES = [
  '收到要求起诉的邮件后在这里登记。指派了律师的，那位律师在「我的案件」里能看到。',
  '律师在系统里分析、生成起诉状后，状态按合同编号自动更新。除了在「⋯」里标为「未用系统，已完成」「不用处理」，状态不能手改。',
  '状态只说明系统里做没做过，不代表已经起诉或立案。',
  '指派后，还没开始的由律师点「已收到」确认，改派后要重新确认；「律师」一列写着确认了没有，在律师下拉框里选「（没确认）」可以只看还没确认的。',
  `邮件收到超过 ${OVERDUE_DAYS} 天还没开始的标红，律师确认过的也一样。`,
  '同一被告另有没完成的登记的，「被告」一列写明几件，点开看是哪几条。只比名称是否一致，要不要合并起诉由律师决定。',
  `完成 ${REGISTER_RETENTION_DAYS} 天后自动删除，需要长期保存请导出。`,
];

export function RulesPopover() {
  return (
    <Popover>
      <PopoverTrigger render={<Button variant="ghost" className="text-muted-foreground" />}>
        <Info />
        登记表使用说明
      </PopoverTrigger>
      <PopoverContent align="end" className="w-96 max-w-[calc(100vw-2rem)] p-4">
        <PopoverTitle>登记表使用说明</PopoverTitle>
        <ul className="list-disc space-y-1.5 pl-4 text-muted-foreground">
          {RULES.map((rule) => (
            <li key={rule}>{rule}</li>
          ))}
        </ul>
      </PopoverContent>
    </Popover>
  );
}
