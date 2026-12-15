// 根组件：工作台骨架（左侧导航 + 顶栏），内容区按 upload → processing → review → preview 四步流程切换；
// 左侧导航「原告信息表」切换到表格维护页（不打断正在进行的案件，返回后流程状态仍在）。
// 后端开启登录时先显示登录页；登录失效后回到登录页，重新登录后流程状态仍在。
import { useState } from 'react';
import { useComplaintFlow } from '@/hooks/useComplaintFlow';
import { useLeaveWarning } from '@/hooks/useLeaveWarning';
import { clearCaseSession, loadCaseSession } from '@/lib/case-session';
import { ResumeCaseBanner } from '@/components/upload/ResumeCaseBanner';
import { useAuth } from '@/hooks/useAuth';
import { useFeatures } from '@/hooks/useFeatures';
import { useLayoutTier } from '@/hooks/useReviewLayout';
import { LoginPage } from '@/components/auth/LoginPage';
import { AppSidebar } from '@/components/layout/AppSidebar';
import { AppTopBar } from '@/components/layout/AppTopBar';
import { TooltipProvider } from '@/components/ui/tooltip';
import { UploadStep } from '@/components/upload/UploadStep';
import { ProcessingStep } from '@/components/processing/ProcessingStep';
import { ReviewStep } from '@/components/review/ReviewStep';
import { PreviewStep } from '@/components/preview/PreviewStep';
import { BranchTablePage } from '@/components/branches/BranchTablePage';
import { UploadGuide } from '@/components/upload/UploadGuide';

export default function App() {
  const flow = useComplaintFlow();
  const auth = useAuth();
  const features = useFeatures(auth.phase === 'ready');
  const tier = useLayoutTier();
  const [view, setView] = useState<'flow' | 'branches'>('flow');
  // 页面打开时读一次：本标签页刷新前有未完成的案件，就在上传页问律师是否继续
  const [savedCase, setSavedCase] = useState(loadCaseSession);
  useLeaveWarning(flow.step !== 'upload');

  if (auth.phase === 'loading') return <div className="min-h-screen bg-background" />;
  if (auth.phase === 'login') return <LoginPage notice={auth.notice} onLogin={auth.login} />;

  const pageTitle = view === 'branches' ? '原告信息表' : '起诉状生成';
  // 审核页、预览页铺满工作区（字段表与右侧面板并排）；上传页带右侧材料清单；处理页只有进度，限宽便于阅读
  // 审核工作区（#257，开关打开时）：审核页不限宽，宽屏下两栏都舒展开；<1600 左侧导航收成图标栏
  const workspaceReview = features.reviewWorkspace && view === 'flow' && flow.step === 'review';
  const contentWidth = workspaceReview
    ? 'max-w-none'
    : flow.step === 'review' || flow.step === 'preview'
      ? 'max-w-[1600px]'
      : flow.step === 'processing'
        ? 'max-w-4xl'
        : 'max-w-6xl';

  return (
    <TooltipProvider delay={300}>
    <div className="flex min-h-screen bg-background">
      <AppSidebar
        view={view}
        onNavigate={setView}
        username={auth.authEnabled ? auth.username : null}
        onLogout={auth.logout}
        collapsed={workspaceReview && tier !== 'wide'}
      />

      <div className="flex min-w-0 flex-1 flex-col">
        <AppTopBar
          title={pageTitle}
          step={view === 'flow' ? flow.step : undefined}
          caseState={view === 'flow' ? flow.caseState : null}
          edits={flow.reviewEdits}
        />

      {view === 'branches' ? (
        <main className="w-full max-w-6xl px-6 py-6">
          <BranchTablePage onBack={() => setView('flow')} />
        </main>
      ) : (
      <main className={`w-full ${contentWidth} px-6 py-6`}>
        {/* 错误提示 */}
        {flow.error && (
          <div className="mb-6 flex items-start gap-3 rounded-lg border border-destructive/30 bg-destructive/10 px-4 py-3 text-sm text-destructive">
            <svg viewBox="0 0 20 20" className="mt-0.5 h-4 w-4 shrink-0 fill-current" aria-hidden><path fillRule="evenodd" d="M10 18a8 8 0 1 0 0-16 8 8 0 0 0 0 16Zm.75-11.25a.75.75 0 0 0-1.5 0v4.5a.75.75 0 0 0 1.5 0v-4.5Zm-.75 8a1 1 0 1 1 0-2 1 1 0 0 1 0 2Z" clipRule="evenodd"/></svg>
            <span>{flow.error}</span>
          </div>
        )}

        {flow.step === 'upload' && savedCase && (
          <ResumeCaseBanner
            saved={savedCase}
            onResume={(caseState, edits) => {
              setSavedCase(null);
              flow.restoreCase(caseState, edits);
            }}
            onDiscard={() => {
              clearCaseSession();
              setSavedCase(null);
            }}
          />
        )}

        {flow.step === 'upload' && (
          <div className="grid items-start gap-5 lg:grid-cols-[1fr_300px]">
          <UploadStep
            onDone={(result, internetAllowed) => {
              setSavedCase(null);
              flow.setUploadResult(result, internetAllowed);
              flow.goToStep('processing');
            }}
            onOpenBranches={() => setView('branches')}
          />
          <div className="lg:sticky lg:top-[calc(var(--spacing-header)+1.5rem)]">
            <UploadGuide />
          </div>
          </div>
        )}

        {flow.step === 'processing' && flow.uploadResult && flow.analyzeKey && (
          <ProcessingStep
            uploadResult={flow.uploadResult}
            internetAllowed={flow.internetAllowed}
            analyzeKey={flow.analyzeKey}
            onDone={(result) => {
              flow.setCaseState(result);
              flow.goToStep('review');
            }}
          />
        )}

        {flow.step === 'review' && flow.caseState && (
          <ReviewStep
            caseState={flow.caseState}
            edits={flow.reviewEdits}
            onEditsChange={flow.setReviewEdits}
            sourcePageFiles={flow.sourcePageFiles}
            onCaseStateChange={flow.setCaseState}
            reviewWorkspace={features.reviewWorkspace}
            // 按钮写的是「返回上传」：直接回上传页。若用 goBack 会退到处理页，
            // 同一请求编号的分析会立刻原样返回，又跳回审核页，看起来像按钮失灵
            onBack={() => flow.goToStep('upload')}
            onDone={(complaintText) => {
              flow.setComplaintText(complaintText);
              flow.goToStep('preview');
            }}
          />
        )}

        {flow.step === 'preview' && flow.complaintText && (
          <PreviewStep
            complaintText={flow.complaintText}
            onBack={flow.goBack}
            onReset={flow.reset}
          />
        )}
      </main>
      )}
      </div>
    </div>
    </TooltipProvider>
  );
}
