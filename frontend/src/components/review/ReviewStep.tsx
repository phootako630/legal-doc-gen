// 第三步：核对信息——先消解 agent 断点（pending），无待决后进入字段审核并生成起诉状。
// 冲突/确认断点经 /api/resume 往返（可多轮）；材料缺失断点为终止态，引导律师新建案件重新上传。
/* eslint-disable max-lines -- 【原型，勿合并】*/
// 律师改字段后重算「系统核对」（#216，useLiveValidations），右侧面板与字段表冲突标记都按重算结论显示；
// 系统重新推出的字段（#422）换进字段表与材料面板，只用来显示，不当成律师的修改。
// 冲突 / 确认断点也放进审核工作区布局（#255，PendingStep）。
import { useState } from 'react';
import { Notice } from '@/components/layout/Notice';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { FilePlus2 } from 'lucide-react';
import { FieldTable } from './FieldTable';
import { ReviewSidebar, type SidebarTab } from './ReviewSidebar';
import { PendingStep } from './PendingStep';
import { FeedbackDialog, type FeedbackTarget } from './FeedbackDialog';
import { ReviewActionBar } from './ReviewActionBar';
import { ReviewWorkspaceLayout } from './ReviewWorkspaceLayout';
import { prototypeGroups, scrollToSelected } from '@/lib/prototype-list-data';
import { useVariant, VariantSwitcher } from './prototype/VariantSwitcher';
import { useLiveValidations } from '@/hooks/useLiveValidations';
import { useMaterialViewReporter } from '@/hooks/useMaterialViewReporter';
import { isAllFieldsMissing } from '@/lib/build-review-fields';
import { mergedPageOfField } from '@/lib/merged-page';
import type { SelectVia } from '@/lib/material-view-report';
import {
  materialPanelView,
  panelFieldSource,
  panelFieldStatus,
  panelFieldValue,
  refreshedCase,
  selectField,
} from '@/lib/review-workspace';
import type { RecheckOutcome, UpdateOutcome } from '@/lib/live-validations';
import type { CaseState } from '@/lib/types';

interface ReviewStepProps {
  caseState: CaseState;
  /** 律师已做的字段修改（存在流程状态里，从预览页返回时恢复） */
  edits: Record<string, string>;
  onEditsChange: (edits: Record<string, string>) => void;
  /** 律师改字段后最近一次重算的结果（同样存在流程状态里，切换页面、从预览页返回时先显示它） */
  recheckOutcome: RecheckOutcome | null;
  onRecheckOutcome: UpdateOutcome;
  /** 提交断点决定；失败抛中文错误。新状态由流程状态换进来，可能仍带 pending */
  onAnswer: (decisions: Record<string, string | null>) => Promise<void>;
  /** 存完修改后生成起诉状并进入预览；失败抛中文错误 */
  onGenerate: () => Promise<void>;
  onBack: () => void;
}

export function ReviewStep({
  caseState: current,
  edits,
  onEditsChange,
  recheckOutcome,
  onRecheckOutcome,
  onAnswer,
  onGenerate,
  onBack,
}: ReviewStepProps) {
  // 会话状态由流程状态持有：resume 往返替换它，字段表格 / 核对结果均从这里渲染
  const [genLoading, setGenLoading] = useState(false);
  const [genError, setGenError] = useState<string | null>(null);
  const [resumeLoading, setResumeLoading] = useState(false);
  const [resumeError, setResumeError] = useState<string | null>(null);
  // 反馈弹窗：target 为 null 表示整体反馈
  const [feedbackOpen, setFeedbackOpen] = useState(false);
  const [feedbackTarget, setFeedbackTarget] = useState<FeedbackTarget | null>(null);
  const openFeedback = (target: FeedbackTarget | null) => {
    setFeedbackTarget(target);
    setFeedbackOpen(true);
  };

  // 审核工作区：选中的字段与右侧当前标签
  const [selectedKey, setSelectedKey] = useState<string | null>(null);
  const [sidebarTab, setSidebarTab] = useState<SidebarTab>('report');
  const [drawerOpen, setDrawerOpen] = useState(false);
  // 「查看字段材料」：点击立即报，键盘切换停留约 1 秒才报（#258）
  const viewReporter = useMaterialViewReporter(current.run_id);
  const handleSelect = (key: string, via: SelectVia = 'click') => {
    const next = selectField(selectedKey, key);
    setSelectedKey(next.selectedKey);
    setSidebarTab('material');
    setDrawerOpen(true); // 抽屉档（<1280）点字段时滑出；并排档无效果，进入抽屉档时会先收起
    viewReporter.selected(key, next.reportField, via);
  };

  const [variant, setVariant] = useVariant(); // 【原型】

  const pending = current.pending;
  // 律师改字段后重算的校验结论；没有修改时就是分析时的
  const live = useLiveValidations(current, edits, recheckOutcome, onRecheckOutcome);

  const handleResume = async (decisions: Record<string, string>) => {
    setResumeLoading(true);
    setResumeError(null);
    try {
      // decisions 里空串按 null 提交（表示该字段仍缺失，交由后端校验重判）
      const normalized: Record<string, string | null> = {};
      for (const [k, v] of Object.entries(decisions)) normalized[k] = v === '' ? null : v;
      await onAnswer(normalized);
    } catch (e) {
      setResumeError(e instanceof Error ? e.message : '提交失败，请重试');
    } finally {
      setResumeLoading(false);
    }
  };

  const handleGenerate = async () => {
    setGenLoading(true);
    setGenError(null);
    try {
      await onGenerate();
    } catch (e) {
      setGenError(e instanceof Error ? e.message : '生成失败，请重试');
    } finally {
      setGenLoading(false);
    }
  };

  // ── 断点：材料缺失（终止态，无法 resume，引导律师新建案件重新上传）──────────────
  if (pending && pending.kind === 'missing') {
    return (
      <div className="flex flex-col gap-4">
        <Notice tone="error">
          <p className="whitespace-pre-wrap">{pending.question}</p>
        </Notice>
        <Card className="flex-row items-center px-4">
          <Button variant="outline" onClick={onBack}>
            <FilePlus2 />
            新建案件
          </Button>
          <p className="text-sm text-muted-foreground">补材料需新建案件，重新上传全部材料。</p>
        </Card>
      </div>
    );
  }

  // ── 断点：冲突 / 确认（可 resume，往返直至 pending=null）────────────────────
  if (pending) {
    return (
      <PendingStep
        caseState={{ ...current, pending }}
        live={live}
        loading={resumeLoading}
        error={resumeError}
        onResume={handleResume}
        onBack={onBack}
        workspace={{ tab: sidebarTab, drawerOpen }}
        onTabChange={setSidebarTab} onDrawerOpenChange={setDrawerOpen}
      />
    );
  }

  // ── 无待决：常规字段审核 + 生成 ────────────────────────────────────────────
  const allMissing = isAllFieldsMissing(current.extracted_fields);
  const shown = refreshedCase(current, live.refreshed);
  const fieldTable = (
    <FieldTable
      extractedFields={current.extracted_fields}
      currentFields={shown.extracted_fields}
      analyzedValidations={current.validations}
      validations={live.validations}
      stale={live.stale}
      initialEdits={edits}
      onEditsChange={onEditsChange}
      selectedKey={selectedKey}
      onSelect={handleSelect}
      pageNote={(f) => mergedPageOfField(current, f)}
      onFeedback={(f) =>
        openFeedback({
          key: f.key,
          label: f.label,
          value: f.editedValue !== undefined ? f.editedValue : f.value,
        })
      }
    />
  );
  const prototype = {
    variant,
    groups: prototypeGroups(current, shown.extracted_fields, edits, live.validations),
    onSelect: (key: string) => { handleSelect(key); scrollToSelected(); },
  };
  const workspace = {
    tab: sidebarTab,
    onTabChange: setSidebarTab,
    material: materialPanelView({ caseState: shown, edits, selectedKey }),
    fieldValue: panelFieldValue({ caseState: shown, edits, selectedKey }),
    fieldSource: panelFieldSource({ caseState: shown, edits, selectedKey }),
    // 与字段表同一份校验结论（live.validations），状态小标与左侧这一行一致
    fieldStatus: panelFieldStatus({
      caseState: shown,
      edits,
      selectedKey,
      validations: live.validations,
    }),
  };

  return (
    <div className="flex flex-col gap-4">
      {/* 全字段缺失警告 */}
      {allMissing && (
        <Notice tone="error">
          没有从材料里读到任何有效信息。请检查文件内容是否完整，再新建案件，重新上传全部材料。
        </Notice>
      )}

      {/* 审核工作区（#257）：按网页可用宽度分三档，分隔条可拖动；<1280 侧栏改为右侧抽屉 */}
      <ReviewWorkspaceLayout
        table={
          // 固定高度由外层布局给，表格在卡片内滚动
          <Card role="region" aria-label="核对案件信息" className="min-h-0 flex-1 gap-0 py-0">
            {fieldTable}
          </Card>
        }
        sidebar={
          <ReviewSidebar caseState={current} live={live} workspace={workspace} className="flex-1" prototype={prototype} />
        }
        drawerOpen={drawerOpen}
        onDrawerOpenChange={setDrawerOpen}
      />

      <ReviewActionBar
        generating={genLoading}
        error={genError}
        onBack={onBack}
        onFeedback={() => openFeedback(null)}
        onGenerate={handleGenerate}
      />

      <VariantSwitcher variant={variant} onChange={setVariant} />

      <FeedbackDialog
        open={feedbackOpen}
        onOpenChange={setFeedbackOpen}
        runId={current.run_id}
        target={feedbackTarget}
      />
    </div>
  );
}
