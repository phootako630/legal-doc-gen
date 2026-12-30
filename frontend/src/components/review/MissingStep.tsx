// 审核步里的断点：材料缺失。不能在这里回答，只能补充材料（现在的分析不再停在这里，升级前的案件还有）
import { FilePlus2 } from 'lucide-react';
import { Notice } from '@/components/layout/Notice';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';

interface MissingStepProps {
  question: string;
  onBack: () => void;
  /** 不能补充的案件不传：叫律师新建案件 */
  onSupplement?: () => void;
}

export function MissingStep({ question, onBack, onSupplement }: MissingStepProps) {
  return (
    <div className="flex flex-col gap-4">
      <Notice tone="error">
        <p className="whitespace-pre-wrap">{question}</p>
      </Notice>
      <Card className="flex-row items-center gap-2 px-4">
        <Button variant="outline" onClick={onBack}>
          <FilePlus2 />
          新建案件
        </Button>
        {onSupplement ? (
          <Button onClick={onSupplement}>补充材料</Button>
        ) : (
          <p className="text-sm text-muted-foreground">补材料需新建案件，重新上传全部材料。</p>
        )}
      </Card>
    </div>
  );
}
