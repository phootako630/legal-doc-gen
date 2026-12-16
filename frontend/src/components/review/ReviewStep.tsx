// 第三步：审核确认——先消解 agent 断点（pending），无待决后进入字段审核并生成起诉状。
// 冲突/确认断点经 /api/resume 往返（可多轮）；材料缺失断点为终止态，引导律师返回上传。
// 律师改字段后重算「系统自动校验」（#216，useLiveValidations），右侧面板与字段表冲突标记都按重算结论显示。
// 审核工作区开关打开时，冲突 / 确认断点也放进工作区布局（#255，PendingStep）。
import { useRef, useState } from 'react';
import { Button } from '@/components/ui/button';
import { Alert, AlertDescription } from '@/components/ui/alert';
import { TriangleAlert, ArrowLeft } from 'lucide-react';
import { FieldTable, type FieldTableHandle } from './FieldTable';
import { ReviewSidebar, type SidebarTab } from './ReviewSidebar';
import { PendingStep } from './PendingStep';
import { FeedbackDialog, type FeedbackTarget } from './FeedbackDialog';
import { ReviewActionBar } from './ReviewActionBar';
import { ReviewWorkspaceLayout } from './ReviewWorkspaceLayout';
import { useLiveValidations } from '@/hooks/useLiveValidations';
import { useMaterialViewReporter } from '@/hooks/useMaterialViewReporter';
import { generateComplaint, resumeCase } from '@/lib/api';
import { isAllFieldsMissing } from '@/lib/build-review-fields';
import type { SelectVia } from '@/lib/material-view-report';
import { materialPanelView, selectField } from '@/lib/review-workspace';
import type { CaseState } from '@/lib/types';

/** 字段表卡片外框：固定高度由外层布局给，表格在卡片内滚动 */
const TABLE_CARD =
  'flex flex-col overflow-hidden rounded-xl bg-card shadow-sm ring-1 ring-foreground/10';

interface ReviewStepProps {
  caseState: CaseState;
  /** 律师已做的字段修改（存在流程状态里，从预览页返回时恢复） */
  edits: Record<string, string>;
  onEditsChange: (edits: Record<string, string>) => void;
  /** 能「查看原件」的文件名：出处点名这些文件的字段显示原件按钮 */
  sourcePageFiles: ReadonlySet<string>;
  /** resume 后的新状态写回流程状态：返回审核页时不再弹已回答过的断点 */
  onCaseStateChange: (next: CaseState) => void;
  /** 审核工作区功能开关（#246，后端 GET /api/features）；关闭时审核页与旧版一致 */
  reviewWorkspace: boolean;
  onBack: () => void;
  onDone: (complaintText: string) => void;
}

export function ReviewStep({
  caseState: current,
  edits,
  onEditsChange,
  sourcePageFiles,
  onCaseStateChange,
  reviewWorkspace,
  onBack,
  onDone,
}: ReviewStepProps) {
  // 会话状态由流程状态持有：resume 往返替换它，字段表格 / 校验报告均从这里渲染
  const tableRef = useRef<FieldTableHandle>(null);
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

  // 审核工作区（开关打开时）：选中的字段与右侧当前标签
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

  const pending = current.pending;
  // 律师改字段后重算的校验结论；没有修改时就是分析时的
  const live = useLiveValidations(current, edits);

  const handleResume = async (decisions: Record<string, string>) => {
    setResumeLoading(true);
    setResumeError(null);
    try {
      // decisions 里空串按 null 提交（表示该字段仍缺失，交由后端校验重判）
      const normalized: Record<string, string | null> = {};
      for (const [k, v] of Object.entries(decisions)) normalized[k] = v === '' ? null : v;
      const next = await resumeCase(current.run_id, normalized);
      onCaseStateChange(next); // 可能仍带 pending，则 PendingResolver 继续下一轮
    } catch (e) {
      setResumeError(e instanceof Error ? e.message : '提交失败，请重试');
    } finally {
      setResumeLoading(false);
    }
  };

  const handleGenerate = async () => {
    const editedFields = tableRef.current?.getEditedFields() ?? current.extracted_fields;
    setGenLoading(true);
    setGenError(null);
    try {
      const result = await generateComplaint(editedFields, current.run_id);
      onDone(result.complaint_text);
    } catch (e) {
      setGenError(e instanceof Error ? e.message : '生成失败，请重试');
    } finally {
      setGenLoading(false);
    }
  };

  // ── 断点：材料缺失（终止态，无法 resume，引导律师返回上传补齐）──────────────
  if (pending && pending.kind === 'missing') {
    return (
      <div className="flex flex-col gap-4">
        <Alert variant="destructive" className="border-red-300 bg-red-50 text-red-900">
          <TriangleAlert className="h-4 w-4 text-red-600" />
          <AlertDescription className="whitespace-pre-wrap">{pending.question}</AlertDescription>
        </Alert>
        <div className="flex justify-start rounded-xl border border-border bg-white px-6 py-4 shadow-sm">
          <Button variant="outline" onClick={onBack} className="gap-2">
            <ArrowLeft className="h-4 w-4" />
            返回上传补齐材料
          </Button>
        </div>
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
        workspace={reviewWorkspace ? { tab: sidebarTab, drawerOpen } : undefined}
        onTabChange={setSidebarTab} onDrawerOpenChange={setDrawerOpen}
      />
    );
  }

  // ── 无待决：常规字段审核 + 生成 ────────────────────────────────────────────
  const allMissing = isAllFieldsMissing(current.extracted_fields);
  const fieldTable = (
    <FieldTable
      ref={tableRef}
      extractedFields={current.extracted_fields}
      validations={live.validations}
      initialEdits={edits}
      onEditsChange={onEditsChange}
      runId={current.run_id}
      sourcePageFiles={sourcePageFiles}
      selectedKey={reviewWorkspace ? selectedKey : undefined}
      onSelect={reviewWorkspace ? handleSelect : undefined}
      onFeedback={(f) =>
        openFeedback({
          key: f.key,
          label: f.label,
          value: f.editedValue !== undefined ? f.editedValue : f.value,
        })
      }
    />
  );
  // 开关关闭时不算材料面板（不走新代码）
  const workspace = reviewWorkspace
    ? {
        tab: sidebarTab,
        onTabChange: setSidebarTab,
        material: materialPanelView({ caseState: current, edits, selectedKey }),
      }
    : undefined;

  return (
    <div className="flex flex-col gap-4">
      {/* 全字段缺失警告 */}
      {allMissing && (
        <Alert variant="destructive" className="border-red-300 bg-red-50 text-red-900">
          <TriangleAlert className="h-4 w-4 text-red-600" />
          <AlertDescription>
            无法从上传的文件中识别有效信息——所有字段均为缺失状态。
            请检查文件内容是否完整，或返回重新上传。
          </AlertDescription>
        </Alert>
      )}

      {reviewWorkspace ? (
        // 审核工作区（#257）：按网页可用宽度分三档，分隔条可拖动；<1280 侧栏改为右侧抽屉
        <ReviewWorkspaceLayout
          table={
            <section aria-label="字段审核" className={`${TABLE_CARD} min-h-0 flex-1`}>
              {fieldTable}
            </section>
          }
          sidebar={
            <ReviewSidebar caseState={current} live={live} workspace={workspace} className="flex-1" />
          }
          drawerOpen={drawerOpen}
          onDrawerOpenChange={setDrawerOpen}
        />
      ) : (
        // 主体：字段表固定一屏高、在卡片内滚动；宽屏（≥1280）校验面板在右侧同高并排，
        // 更窄时排到表格下方，把宽度留给值列
        <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_320px] 2xl:grid-cols-[minmax(0,1fr)_360px]">
          <section
            aria-label="字段审核"
            className={`${TABLE_CARD} h-[calc(100vh-var(--spacing-header)-9rem)] min-h-[520px]`}
          >
            {fieldTable}
          </section>
          <ReviewSidebar caseState={current} live={live} />
        </div>
      )}

      <ReviewActionBar
        generating={genLoading}
        error={genError}
        onBack={onBack}
        onFeedback={() => openFeedback(null)}
        onGenerate={handleGenerate}
      />

      <FeedbackDialog
        open={feedbackOpen}
        onOpenChange={setFeedbackOpen}
        runId={current.run_id}
        target={feedbackTarget}
      />
    </div>
  );
}
