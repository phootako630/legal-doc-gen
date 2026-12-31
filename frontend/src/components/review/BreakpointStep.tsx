// 审核步停在断点时显示哪一页：材料缺失为终止态，引导律师补充材料；问本案是哪份合同的（#635）单独一页，这时还没有抽取字段；
// 冲突 / 确认放进审核工作区布局（#255）。
import type { useFieldSelection } from '@/hooks/useFieldSelection';
import type { CaseState, Decisions, PendingDecision } from '@/lib/types';
import { ContractChoiceStep } from './ContractChoiceStep';
import { MissingStep } from './MissingStep';
import { PendingStep } from './PendingStep';

interface BreakpointStepProps {
  caseState: CaseState & { pending: PendingDecision };
  loading: boolean;
  error: string | null;
  onResume: (decisions: Decisions) => void;
  onBack: () => void;
  onSupplement?: () => void;
  selection: ReturnType<typeof useFieldSelection>;
}

export function BreakpointStep({ caseState, selection, ...props }: BreakpointStepProps) {
  const { pending, version } = caseState;
  if (pending.kind === 'missing') {
    const { onBack, onSupplement } = props;
    return <MissingStep question={pending.question} onBack={onBack} onSupplement={onSupplement} />;
  }
  if (pending.kind === 'contract') {
    return <ContractChoiceStep key={version} pending={pending} {...props} />;
  }
  return (
    <PendingStep
      caseState={caseState}
      {...props}
      workspace={{ tab: selection.tab, drawerOpen: selection.drawerOpen }}
      onTabChange={selection.setTab}
      onDrawerOpenChange={selection.setDrawerOpen}
    />
  );
}
