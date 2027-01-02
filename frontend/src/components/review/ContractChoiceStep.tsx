// 审核步里的断点：材料里有几份合同，按合同编号认不准本案那一份（#635）。列出各份合同和认不准的原因，请律师选本案的情形，
// 再标出哪份是本案合同（或哪份是主合同、哪些是订单）。不替律师预选；这时还没有抽取字段，没有可核对的内容，不带侧栏。
import { useState } from 'react';
import { Check, FilePlus2, Loader2 } from 'lucide-react';
import { Notice } from '@/components/layout/Notice';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import {
  CONTRACT_CHOICE_KEY,
  EMPTY_DRAFT,
  toAnswer,
  type ContractDraft,
} from '@/lib/contract-choice';
import { previousAnswer } from '@/lib/supplement-changes';
import type { Decisions, PendingDecision } from '@/lib/types';
import { ContractChoiceForm } from './ContractChoiceForm';

interface ContractChoiceStepProps {
  pending: PendingDecision;
  loading: boolean;
  error: string | null;
  onResume: (decisions: Decisions) => void;
  onBack: () => void;
  /** 不能补充的案件不传，不显示按钮 */
  onSupplement?: () => void;
}

export function ContractChoiceStep({
  pending,
  loading,
  error,
  onResume,
  onBack,
  onSupplement,
}: ContractChoiceStepProps) {
  const [draft, setDraft] = useState<ContractDraft>(EMPTY_DRAFT);
  // 提交时缺了什么；改了选择就不再显示
  const [missing, setMissing] = useState<string | null>(null);
  const contracts = pending.contracts ?? [];
  const previous = previousAnswer(pending.previous_values, CONTRACT_CHOICE_KEY);
  const change = (next: ContractDraft) => {
    setDraft(next);
    setMissing(null);
  };
  const submit = () => {
    const result = toAnswer(draft, contracts);
    if ('error' in result) setMissing(result.error);
    else onResume({ [CONTRACT_CHOICE_KEY]: result.answer });
  };
  const shownError = missing ?? error;

  return (
    <Card>
      <CardHeader>
        <CardTitle>请确认本案是哪份合同</CardTitle>
        <CardDescription>提交后系统接着分析，通常要几分钟，不用在页面上等</CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        <Notice icon={null} role="note">
          <p>{pending.question}</p>
          {previous && <p>{previous}</p>}
        </Notice>

        <ContractChoiceForm
          contracts={contracts}
          draft={draft}
          disabled={loading}
          onChange={change}
          canSupplement={onSupplement !== undefined}
        />

        {shownError && <Notice tone="error">{shownError}</Notice>}

        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Button variant="outline" onClick={onBack} disabled={loading}>
              <FilePlus2 />
              新建案件
            </Button>
            {onSupplement && (
              <Button variant="outline" onClick={onSupplement} disabled={loading}>补充材料</Button>
            )}
          </div>
          <Button onClick={submit} disabled={loading} className="min-w-40">
            {loading ? <Loader2 className="animate-spin" /> : <Check />}
            {loading ? '分析中…' : '提交并继续'}
          </Button>
        </div>
      </CardContent>
    </Card>
  );
}
