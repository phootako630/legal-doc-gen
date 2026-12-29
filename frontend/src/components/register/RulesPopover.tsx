// 「登记表使用说明」：起诉登记表的状态怎么来、标红和自动删除的规则，点开才看
import { Info } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Popover, PopoverContent, PopoverTitle, PopoverTrigger } from '@/components/ui/popover';
import { OVERDUE_DAYS, REGISTER_RETENTION_DAYS } from '@/lib/register';

const RULES = [
  '收到要求起诉的邮件后，在此登记。已指派律师的，该律师可在「我的案件」中看到。',
  '律师在系统中开始分析、生成起诉状后，系统会按合同编号匹配登记并自动更新状态。',
  '只有「未用系统，已完成」和「不用处理」需要手动标记，请在「⋯」菜单中选择；其他状态不能手动修改。',
  '状态仅表示系统中是否已处理，不代表案件已经起诉或立案。',
  '指派律师后，还没开始的登记需由律师点击「已收到」确认；改派后需重新确认。「律师」列显示是否已确认；在律师筛选下拉框中选择「（没确认）」可只看未确认的登记。',
  `邮件收到超过 ${OVERDUE_DAYS} 天仍未开始的登记会标红；无论律师是否已确认，都会标红。`,
  '同一被告还有其他未完成登记时，「被告」列会显示件数，点开可查看具体条目。系统只按被告名称是否一致判断，是否合并起诉由律师决定。',
  `已生成起诉状或已手动标记的登记，从首次生成或标记那天算起（两个日期都有的，按较早的算），满 ${REGISTER_RETENTION_DAYS} 天后自动删除；需要长期保存的，请先导出。`,
];

export function RulesPopover() {
  return (
    <Popover>
      <PopoverTrigger render={<Button variant="ghost" className="text-muted-foreground" />}>
        <Info />
        登记表使用说明
      </PopoverTrigger>
      <PopoverContent
        align="end"
        className="max-h-(--available-height) w-lg max-w-[calc(100vw-2rem)] overflow-y-auto p-4"
      >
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
