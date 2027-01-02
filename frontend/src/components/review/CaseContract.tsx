// 审核页上方写明当时选的本案合同，可以改选（#640）；系统没问过这一题的不显示。改选之前律师改过的几栏照样保留，
// 可能是按原来的合同改的，列出来请律师核对；改选后又补充材料、不再需要选合同的，照样列
import { Notice } from '@/components/layout/Notice';
import { Button } from '@/components/ui/button';
import { answerText } from '@/lib/contract-choice';
import { editsToCheck } from '@/lib/supplement-changes';
import type { CaseState } from '@/lib/types';
import { FieldLinks, type Select } from './AttentionParts';

interface CaseContractProps {
  caseState: CaseState;
  edits: Record<string, string>;
  disabled: boolean;
  onSelect: Select;
  /** 不能改选的案件不传，不显示按钮 */
  onRechoose?: () => void;
}

export function CaseContract({ caseState, edits, disabled, onSelect, onRechoose }: CaseContractProps) {
  const choice = caseState.contract_choice;
  const toCheck = editsToCheck(caseState, edits);
  return (
    <>
      {choice && (
        <div className="flex items-center gap-3 text-sm">
          <p className="min-w-0 break-words">
            <span className="text-muted-foreground">本案合同：</span>
            {answerText(choice)}
          </p>
          {onRechoose && (
            <Button variant="outline" size="sm" onClick={onRechoose} disabled={disabled}>改选</Button>
          )}
        </div>
      )}
      {toCheck.length > 0 && (
        <Notice role="note">
          改选本案合同之前您改过这几栏，仍按您改的，请核对是否适用于现在的本案合同：
          <FieldLinks rows={toCheck} onSelect={onSelect} />
        </Notice>
      )}
    </>
  );
}
