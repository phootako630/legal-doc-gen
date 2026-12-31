// 字段表里律师改过的一栏，补充材料后系统给出了别的值（#598）：写明新值，点「改用新值」换过去，不点就保留律师的
import { Button } from '@/components/ui/button';
import { valueText } from '@/lib/supplement-changes';

interface NewValueProps {
  /** 系统给这一栏的值，已按律师其他的修改重算，与点了之后显示的相同；没有值为 null */
  value: string | null;
  onUse: () => void;
}

export function NewValue({ value, onUse }: NewValueProps) {
  const text = valueText(value);
  return (
    <div className="flex flex-wrap items-start gap-2 text-xs">
      <p className="line-clamp-3 min-w-0 flex-1 basis-40 break-words" title={text}>
        <span className="text-muted-foreground">补充材料后的新值：</span>
        {text}
      </p>
      <Button variant="outline" size="xs" onClick={onUse}>改用新值</Button>
    </div>
  );
}
