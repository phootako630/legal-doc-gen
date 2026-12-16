// 审核步里的断点（冲突 / 确认）：律师逐字段定取值后经 /api/resume 恢复（PendingResolver）。
// 审核工作区开关打开时（#255）断点也放进工作区布局：律师点某个候选值，右侧材料面板显示它的来源（各来源分小标签），
// 选之前能先核对；选哪个值仍由律师定，系统不替律师选。开关关闭时与旧版一致，只有 PendingResolver。
import { useState } from 'react';
import type { LiveValidations } from '@/lib/live-validations';
import { candidateSourceView, pendingInputs, type CandidateFocus } from '@/lib/review-workspace';
import type { CaseState, FieldOption, PendingDecision } from '@/lib/types';
import { PendingResolver } from './PendingResolver';
import { ReviewSidebar, type SidebarTab } from './ReviewSidebar';
import { ReviewWorkspaceLayout } from './ReviewWorkspaceLayout';

/** 开关打开时的工作区状态（与审核页共用：侧栏标签、抽屉开合）；不传即开关关闭 */
export interface PendingWorkspace {
  tab: SidebarTab;
  drawerOpen: boolean;
}

interface PendingStepProps {
  caseState: CaseState & { pending: PendingDecision };
  live: LiveValidations;
  loading: boolean;
  error: string | null;
  onResume: (decisions: Record<string, string>) => void;
  onBack: () => void;
  workspace?: PendingWorkspace;
  onTabChange: (tab: SidebarTab) => void;
  onDrawerOpenChange: (open: boolean) => void;
}

export function PendingStep({
  caseState,
  live,
  workspace,
  onTabChange,
  onDrawerOpenChange,
  ...resolverProps
}: PendingStepProps) {
  const { pending } = caseState;
  // 律师点的候选值，记下属于哪一轮断点：进入下一轮（resume 后换了 pending）即不再显示上一轮的来源
  const [candidate, setCandidate] = useState<{ of: PendingDecision; focus: CandidateFocus } | null>(
    null,
  );
  // 断点输入框的值放在这里，不放进 PendingResolver：工作区跨 1280 宽换布局会重新挂载它，律师没提交的选择不能丢
  // （PR #310 Codex 评审）。进入下一轮断点时按新一轮的字段重新取初值
  const [inputs, setInputs] = useState(() => ({
    of: pending,
    values: pendingInputs(pending, caseState.extracted_fields),
  }));
  const values =
    inputs.of === pending ? inputs.values : pendingInputs(pending, caseState.extracted_fields);
  const handleFocus = (fieldKey: string, option: FieldOption) => {
    setCandidate({ of: pending, focus: { fieldKey, option } });
    onTabChange('material');
    onDrawerOpenChange(true); // 抽屉档（<1280）点候选值时滑出
  };
  const resolver = (
    <PendingResolver
      {...resolverProps}
      pending={pending}
      values={values}
      onValuesChange={(next) => setInputs({ of: pending, values: next })}
      onOptionFocus={workspace ? handleFocus : undefined}
    />
  );
  if (!workspace) return resolver;
  const focus = candidate?.of === pending ? candidate.focus : null;
  return (
    <ReviewWorkspaceLayout
      table={<div className="min-h-0 flex-1 overflow-y-auto">{resolver}</div>}
      sidebar={
        <ReviewSidebar
          caseState={caseState}
          live={live}
          workspace={{
            tab: workspace.tab,
            onTabChange,
            material: candidateSourceView({ caseState, focus }),
          }}
          className="flex-1"
        />
      }
      drawerOpen={workspace.drawerOpen}
      onDrawerOpenChange={onDrawerOpenChange}
    />
  );
}
