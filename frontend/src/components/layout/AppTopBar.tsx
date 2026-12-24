// 工作台顶栏：当前页标题、案件标题（原告 与 被告 · 合同编号）、起诉状就绪度、保存状态、紧凑步骤条与「意见反馈」按钮
import { GeneralFeedbackDialog } from './GeneralFeedbackDialog';
import { SaveIndicator } from './SaveIndicator';
import { Stepper } from './Stepper';
import type { SavePhase } from '@/lib/auto-save';
import { caseTitle } from '@/lib/case-title';
import { cn } from '@/lib/utils';
import type { CaseState, FlowStep } from '@/lib/types';

interface AppTopBarProps {
  title: string;
  /** 流程页才有步骤条；原告信息表页不传 */
  step?: FlowStep;
  /** 分析完成后才有：显示案件标题与就绪度 */
  caseState?: CaseState | null;
  /** 律师在审核页的修改：案件标题按改后的值显示 */
  edits?: Record<string, string>;
  /** 审核页的修改存上没有 */
  savePhase?: SavePhase;
}

/**
 * 就绪度：只有全部填空齐备且无冲突（100%）才显示绿色；
 * 还有【待补充】时一律琥珀色起步，避免律师看到绿色误以为可以直接使用。
 * 它按分析结果计算、不含审核页的修改，所以只在审核页显示；预览页以右侧面板的标记计数为准
 */
function Readiness({ value }: { value: number }) {
  const tone =
    value >= 100 ? 'bg-status-ok' : value >= 50 ? 'bg-amber-500' : 'bg-status-missing';
  return (
    <div className="flex items-center gap-2" title="起诉状就绪度：按分析结果计算，不含本页修改；填空齐备且无冲突为 100%">
      <span className="text-xs text-muted-foreground">就绪度</span>
      <span className="h-1.5 w-16 overflow-hidden rounded-full bg-muted">
        <span className={cn('block h-full rounded-full', tone)} style={{ width: `${value}%` }} />
      </span>
      <span className="text-sm font-semibold tabular-nums">{value}%</span>
    </div>
  );
}

export function AppTopBar({ title, step, caseState, edits, savePhase }: AppTopBarProps) {
  const ct = caseState ? caseTitle(caseState.extracted_fields, edits) : null;
  // @container：步骤条按顶栏实际宽度切换紧凑样式（见 Stepper）；标题区 overflow-hidden 兜底，极窄时也不会被步骤条盖住
  return (
    <header className="@container sticky top-0 z-20 flex h-header shrink-0 items-center gap-3 border-b border-border bg-white px-3 sm:gap-6 sm:px-6">
      <div className="flex min-w-0 flex-1 items-baseline gap-3 overflow-hidden">
        <h1 className="shrink-0 whitespace-nowrap text-base font-semibold">{title}</h1>
        {ct?.parties && (
          <p className="truncate text-sm text-muted-foreground" title={ct.parties}>
            {ct.parties}
            {ct.contractNo && <span className="ml-2 text-xs">合同 {ct.contractNo}</span>}
          </p>
        )}
      </div>
      {savePhase && <SaveIndicator phase={savePhase} />}
      {caseState && step === 'review' && (
        <Readiness value={caseState.readiness} />
      )}
      {step && <Stepper currentStep={step} />}
      {/* 意见反馈各页共用：步骤取当前流程步骤（原告信息表页记为 other），会话号取当前案件 */}
      <GeneralFeedbackDialog step={step ?? 'other'} runId={caseState?.run_id} />
    </header>
  );
}
