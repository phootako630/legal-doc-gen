// 改选本案合同（#640）：带出原来的选择，改完按新的选择重新分析全部材料。选项与停下来问的那一页相同（ContractChoiceForm）
import { ArrowRight, Loader2 } from 'lucide-react';
import { Notice } from '@/components/layout/Notice';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import type { Rechoose } from '@/hooks/useRechoose';
import type { ContractOption } from '@/lib/types';
import { ContractChoiceForm } from './ContractChoiceForm';

interface ContractRechooseStepProps {
  rechoose: Rechoose;
  contracts: ContractOption[];
}

export function ContractRechooseStep({ rechoose, contracts }: ContractRechooseStepProps) {
  const { draft, starting, refusal } = rechoose;
  return (
    <Card>
      <CardHeader>
        <CardTitle>改选本案合同</CardTitle>
        <CardDescription>
          按新的选择重新分析全部材料，通常要几分钟，您改过的内容会保留。分析成功后换成新的结果，不能退回。
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        <ContractChoiceForm
          contracts={contracts}
          draft={draft}
          disabled={starting}
          onChange={rechoose.change}
          canSupplement
        />

        {refusal && (
          <Notice tone={refusal.tone} icon={refusal.tone === 'info' ? null : undefined}>
            <p>{refusal.reason}</p>
            {refusal.canRetry && <p>选择还在，稍后直接再点一次「重新分析」即可。</p>}
          </Notice>
        )}

        <div className="flex flex-wrap items-center justify-between gap-2">
          <Button variant="outline" onClick={rechoose.close} disabled={starting}>返回案件</Button>
          <Button onClick={() => void rechoose.start()} disabled={starting} className="min-w-32">
            {starting ? '正在提交…' : '重新分析'}
            {starting ? <Loader2 className="animate-spin" /> : <ArrowRight />}
          </Button>
        </div>
      </CardContent>
    </Card>
  );
}
