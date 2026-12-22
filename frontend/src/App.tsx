// 根组件：工作台骨架（左侧导航 + 顶栏），内容区按 upload → processing → review → preview 四步流程切换；
// 左侧导航「原告信息表」「账号管理」（仅管理员）切换到对应页面（不打断正在进行的案件，返回后流程状态仍在）。
// 查到登录状态后才进入工作台；后端开启登录时先显示登录页；登录失效后回到登录页，重新登录后流程状态仍在。
// 换了登录账号则整个工作台重新挂载，上一个人的案件不带给下一个人。
// 网址带邀请 / 重设链接时先显示设密码的页面，不论是否已登录。
import { useState } from 'react';
import { Loader2 } from 'lucide-react';
import { useComplaintFlow } from '@/hooks/useComplaintFlow';
import { useLeaveWarning } from '@/hooks/useLeaveWarning';
import { clearCaseSession, loadCaseSession } from '@/lib/case-session';
import { ResumeCaseBanner } from '@/components/upload/ResumeCaseBanner';
import { useAccountLink } from '@/hooks/useAccountLink';
import { useAuth, type AuthState } from '@/hooks/useAuth';
import { useLayoutTier } from '@/hooks/useReviewLayout';
import { AccountsPage } from '@/components/accounts/AccountsPage';
import { AccountLinkPage } from '@/components/auth/AccountLinkPage';
import { LoginPage } from '@/components/auth/LoginPage';
import { OfflinePage } from '@/components/auth/OfflinePage';
import { AppSidebar, type AppView } from '@/components/layout/AppSidebar';
import { AppTopBar } from '@/components/layout/AppTopBar';
import { TooltipProvider } from '@/components/ui/tooltip';
import { UploadStep } from '@/components/upload/UploadStep';
import { ProcessingStep } from '@/components/processing/ProcessingStep';
import { ReviewStep } from '@/components/review/ReviewStep';
import { PreviewStep } from '@/components/preview/PreviewStep';
import { BranchTablePage } from '@/components/branches/BranchTablePage';
import { UploadGuide } from '@/components/upload/UploadGuide';

export default function App() {
  const auth = useAuth();
  if (auth.phase === 'loading') {
    return (
      <div className="flex min-h-screen items-center justify-center bg-background">
        <Loader2 aria-label="正在连接服务器" className="h-6 w-6 animate-spin text-muted-foreground" />
      </div>
    );
  }
  // 邀请 / 重设链接的令牌还在地址栏里，连上后照常打开
  if (auth.phase === 'offline') return <OfflinePage onRetry={auth.reconnect} />;
  // 换人时按 key 重新挂载：案件、字段修改、停在哪一页都清空，上一个人还没返回的请求结果也落不到新页面上；
  // 同一人过期后重新登录 key 不变，案件还在
  return <Workspace key={auth.caseOwner ?? ''} auth={auth} />;
}

function Workspace({ auth }: { auth: AuthState }) {
  const flow = useComplaintFlow(auth.caseOwner);
  const tier = useLayoutTier();
  const link = useAccountLink();
  const [chosenView, setView] = useState<AppView>('flow');
  // 被取消管理员、或换成律师账号登录后，不停留在账号管理页
  const view = chosenView === 'accounts' && !auth.isAdmin ? 'flow' : chosenView;
  // 页面打开时读一次：本标签页刷新前有未完成的案件，就在上传页问律师是否继续
  const [savedCase, setSavedCase] = useState(() => loadCaseSession(auth.caseOwner));
  useLeaveWarning(flow.step !== 'upload');

  if (link.token) {
    return (
      <AccountLinkPage
        key={link.token}
        token={link.token}
        signedInAs={auth.displayName}
        hasOpenCase={flow.step !== 'upload' || savedCase !== null}
        onSignOut={async () => {
          await auth.logout();
          // 退出前已提醒「没处理完的案件也会关闭」：即使接着用链接的是同一个人，也从头开始
          flow.reset();
          setSavedCase(null);
        }}
        onDone={(status) => {
          link.clear();
          setView('flow');
          auth.enter(status);
        }}
        onLeave={link.clear}
      />
    );
  }
  if (auth.phase === 'login') return <LoginPage notice={auth.notice} onLogin={auth.login} />;

  const pageTitle = { flow: '起诉状生成', branches: '原告信息表', accounts: '账号管理' }[view];
  // 审核页、预览页铺满工作区（字段表与右侧面板并排）；上传页带右侧材料清单；处理页只有进度，限宽便于阅读
  // 审核工作区（#257）：审核页不限宽，宽屏下两栏都舒展开；<1600 左侧导航收成图标栏
  const workspaceReview = view === 'flow' && flow.step === 'review';
  const contentWidth = workspaceReview
    ? 'max-w-none'
    : flow.step === 'preview'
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
        isAdmin={auth.isAdmin}
        displayName={auth.authEnabled ? auth.displayName : null}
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
          <BranchTablePage isAdmin={auth.isAdmin} onBack={() => setView('flow')} />
        </main>
      ) : view === 'accounts' ? (
        <main className="w-full max-w-6xl px-6 py-6">
          <AccountsPage selfUsername={auth.username} onSelfChanged={auth.refresh} />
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
            onCaseStateChange={flow.setCaseState}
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
