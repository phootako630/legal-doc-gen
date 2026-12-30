// 字段表里律师改过的一栏，补充材料后系统给出了别的值（#598）：写明新值，点「改用新值」换过去，不点就保留律师的
import { Button } from '@/components/ui/button';

export function NewValue({ value, onUse }: { value: string; onUse: () => void }) {
  return (
    <div className="mt-1 flex flex-wrap items-start gap-2 text-xs">
      <p className="line-clamp-3 min-w-0 flex-1 basis-40 break-words" title={value}>
        <span className="text-muted-foreground">补充材料后的新值：</span>
        {value}
      </p>
      <Button variant="outline" size="xs" onClick={onUse}>改用新值</Button>
    </div>
  );
}
