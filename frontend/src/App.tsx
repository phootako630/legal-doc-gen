// 根组件：工作台骨架（左侧导航 + 顶栏），内容区按 upload → processing → review → preview 四步流程切换；
// 左侧导航「我的案件」「原告信息表」「使用说明」以及管理员的「起诉登记表」「账号管理」切换到对应页面（不打断正在进行的案件，返回后流程状态仍在）。
// 查到登录状态后才进入工作台；后端开启登录时先显示登录页；登录失效后回到登录页，重新登录后流程状态仍在。
// 换了登录账号则整个工作台重新挂载，上一个人的案件不带给下一个人。
// 网址带邀请 / 重设链接时先显示设密码的页面，不论是否已登录。
import { useCallback, useEffect, useState } from 'react';
import { Loader2, UserRoundCheck } from 'lucide-react';
import type { LeaveRisk } from '@/lib/opened-case';
import { useComplaintFlow } from '@/hooks/useComplaintFlow';
import { useCaseWatch } from '@/hooks/useCaseWatch';
import { useLeaveGuard } from '@/hooks/useLeaveGuard';
import { useLeaveWarning } from '@/hooks/useLeaveWarning';
import { useMyEntries } from '@/hooks/useMyEntries';
import { useOverdueCount } from '@/hooks/useOverdueCount';
import { useRechoose } from '@/hooks/useRechoose';
import { useSupplement } from '@/hooks/useSupplement';
import { useUploadDraft } from '@/hooks/useUploadDraft';
import { useAccountLink } from '@/hooks/useAccountLink';
import { useAuth, type AuthState } from '@/hooks/useAuth';
import { useLayoutTier } from '@/hooks/useReviewLayout';
import { waitingCount } from '@/lib/my-entries';
import { AccountsPage } from '@/components/accounts/AccountsPage';
import { AccountLinkPage } from '@/components/auth/AccountLinkPage';
import { LoginPage } from '@/components/auth/LoginPage';
import { OfflinePage } from '@/components/auth/OfflinePage';
import { AppSidebar, type AppView } from '@/components/layout/AppSidebar';
import { AppTopBar } from '@/components/layout/AppTopBar';
import { LeaveDialog } from '@/components/layout/LeaveDialog';
import { Notice, NoticeLink } from '@/components/layout/Notice';
import { PageBody, type PageWidth } from '@/components/layout/PageBody';
import { Button } from '@/components/ui/button';
import { TooltipProvider } from '@/components/ui/tooltip';
import { AnalysisNotices } from '@/components/cases/AnalysisNotices';
import { AssignedEntriesNotice } from '@/components/cases/AssignedEntriesNotice';
import { CaseNotices } from '@/components/cases/CaseNotices';
import { ConflictNotices } from '@/components/cases/ConflictNotices';
import { FailedCase } from '@/components/cases/FailedCase';
import { MyCasesPage } from '@/components/cases/MyCasesPage';
import { UnfinishedCasesNotice } from '@/components/cases/UnfinishedCasesNotice';
import { GuidePage } from '@/components/guide/GuidePage';
import { SupplementStep } from '@/components/upload/SupplementStep';
import { UploadStep } from '@/components/upload/UploadStep';
import { ProcessingStep } from '@/components/processing/ProcessingStep';
import { CaseSkeleton } from '@/components/review/CaseSkeleton';
import { ContractRechooseStep } from '@/components/review/ContractRechooseStep';
import { ReviewStep } from '@/components/review/ReviewStep';
import { PreviewStep } from '@/components/preview/PreviewStep';
import { BranchTablePage } from '@/components/branches/BranchTablePage';
import { RegisterPage } from '@/components/register/RegisterPage';
import { UploadGuide } from '@/components/upload/UploadGuide';

/** 只有管理员能进的页面 */
const ADMIN_VIEWS: AppView[] = ['register', 'accounts'];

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
  const signedIn = auth.phase === 'ready';
  const watch = useCaseWatch(signedIn);
  const flow = useComplaintFlow(auth.caseOwner, signedIn, watch.track, watch.recheck);
  const tier = useLayoutTier();
  const link = useAccountLink();
  const [chosenView, setView] = useState<AppView>('flow');
  // 被取消管理员、或换成律师账号登录后，不停留在管理员的页面
  const view = ADMIN_VIEWS.includes(chosenView) && !auth.isAdmin ? 'flow' : chosenView;
  const overdue = useOverdueCount(signedIn && auth.isAdmin, view);
  // 刚结束分析的案件：对应的登记状态可能变了，分给本人的起诉要求跟着重新读取
  const ended = watch.notices.map((c) => `${c.run_id}:${c.status}`).join();
  const assigned = useMyEntries(signedIn, `${view}|${flow.step}|${ended}`);
  // 管理员可能刚把登记指派给自己：登记表每次读取后，两处件数都更新
  const { setCount: setOverdue } = overdue;
  const { reload: reloadAssigned } = assigned;
  const onRegisterLoaded = useCallback(
    (count: number) => {
      setOverdue(count);
      void reloadAssigned();
    },
    [setOverdue, reloadAssigned],
  );
  const draft = useUploadDraft(signedIn, flow.startAnalysis);
  const guard = useLeaveGuard();
  // 正看着的案件不用提醒；caseState 换了（如断点作答后又跑完一次）也要重新告诉它
  const { show } = watch;
  const shownCase = view === 'flow' && !link.token ? (flow.runId ?? null) : null;
  const caseState = flow.caseState;
  useEffect(() => {
    show(shownCase, caseState !== null && caseState.status !== 'analyzing');
  }, [show, shownCase, caseState]);

  // 每次生成后重新读取列表：预览页的定稿入口看列表里这个案件的定稿状态
  const { reload: reloadCases } = watch;
  const { complaint } = flow;
  useEffect(() => {
    if (complaint) void reloadCases();
  }, [complaint, reloadCases]);

  /** 案件有内容会丢时问律师，返回是否仍要离开；选留下就回到案件页，说明和保存状态都在那里 */
  const confirmDiscard = async (risk: LeaveRisk) => {
    const leave = await guard.ask(risk);
    if (!leave) {
      link.clear();
      setView('flow');
    }
    return leave;
  };
  const rerun = {
    flow,
    onAnalyzing: (runId: string) => watch.track(runId, true),
    onUnsure: watch.recheck,
    confirmDiscard,
  };
  const supplement = useSupplement(rerun);
  const rechoose = useRechoose(rerun);
  /** 正在补充材料或改选本案合同，审核页先藏起来 */
  const aside = supplement.visible || rechoose.visible;
  useLeaveWarning(() => flow.hasUnsaved() || draft.busy || supplement.busy);
  /** 离开当前案件前：等修改存上；会丢东西时问律师，返回是否可以离开 */
  const canLeave = async () => {
    const risk = await flow.settle();
    return risk === null || confirmDiscard(risk);
  };
  /** 选好、还没开始分析的材料会丢时问律师，返回是否可以离开 */
  const canDropDraft = async () => {
    if (draft.busy) return guard.ask({ reason: 'upload' });
    return !supplement.busy || guard.ask({ reason: 'supplement' });
  };
  // 切换页面不关案件，还没开始分析的材料也留着，不用问
  const navigate = (next: AppView) => {
    flow.cancelOpen();
    setView(next);
  };
  /** 从列表、提醒打开案件。还没开始分析的材料只能留一处，要先问；真的打开了才清掉，打不开时材料还在 */
  const openCase = async (runId: string) => {
    // 正在给这个案件补充材料：回到补充材料页，选好的都还在
    if (supplement.visible && supplement.runId === runId) return navigate('flow');
    if (!(await canDropDraft())) return;
    if (!(await flow.openCase(runId, confirmDiscard))) return;
    if (draft.busy) draft.clear();
    supplement.clear();
    setView('flow');
  };
  /** 退出登录，返回是否退出了 */
  const signOut = async () => {
    if (!(await canDropDraft())) return false;
    if (!(await canLeave())) return false;
    await auth.logout();
    supplement.clear();
    if (draft.busy) {
      draft.clear();
      flow.reset(); // 正在提交的那次，受理后也不再转到它的进度页
    }
    return true;
  };
  const leaveCase = async () => {
    if (!(await canDropDraft()) || !(await canLeave())) return;
    supplement.clear();
    flow.reset();
  };
  /** 不补充了，回到案件 */
  const closeSupplement = async () => {
    if (await canDropDraft()) supplement.clear();
  };
  const leaveDialog = <LeaveDialog prompt={guard.prompt} />;

  if (link.token) {
    return (
      <>
        <AccountLinkPage
          key={link.token}
          token={link.token}
          signedInAs={auth.displayName}
          hasOpenCase={flow.step !== 'upload' || flow.restoring !== null}
          onSignOut={async () => {
            if (!(await signOut())) return;
            // 退出前已说明「页面上打开的案件会关闭」：即使接着用链接的是同一个人，也从头开始
            flow.reset();
          }}
          onDone={(status) => {
            link.clear();
            setView('flow');
            auth.enter(status);
          }}
          onLeave={link.clear}
        />
        {leaveDialog}
      </>
    );
  }
  if (auth.phase === 'login') return <LoginPage notice={auth.notice} onLogin={auth.login} />;

  const pageTitle = {
    flow: '起诉状生成',
    cases: '我的案件',
    branches: '原告信息表',
    register: '起诉登记表',
    accounts: '账号管理',
    guide: '使用说明',
  }[view];
  // 审核页、预览页铺满工作区（字段表与右侧面板并排）；上传页带右侧材料清单；处理页只有进度，限宽便于阅读
  // 审核工作区（#257）：审核页不限宽，宽屏下两栏都舒展开；<1600 左侧导航收成图标栏
  const workspaceReview = view === 'flow' && flow.step === 'review' && !aside;
  // 正在取回案件时先按审核页摆放（骨架也是审核页的样子），取回后内容不横移
  const reviewLayout = workspaceReview || (view === 'flow' && flow.restoring === 'loading');
  const flowWidth: PageWidth = reviewLayout
    ? 'full'
    : flow.step === 'preview'
      ? 'wide'
      : flow.step === 'processing'
        ? 'narrow'
        : 'normal';
  const inCase = flow.step === 'review' || flow.step === 'preview';
  // 停在断点时还没有可改的字段，不显示保存状态
  const canEdit = workspaceReview && flow.caseState?.status !== 'pending';

  return (
    <TooltipProvider delay={300}>
    <div className="flex min-h-screen bg-background">
      <AppSidebar
        view={view}
        onNavigate={navigate}
        isAdmin={auth.isAdmin}
        overdueCount={overdue.count}
        assignedCount={waitingCount(assigned.data?.entries ?? []).count}
        displayName={auth.authEnabled ? auth.displayName : null}
        onLogout={async () => {
          if (await signOut()) flow.discardLost();
        }}
        collapsed={
          (reviewLayout && tier !== 'wide') ||
          (view === 'flow' && flow.step === 'preview' && tier === 'drawer')
        }
      />

      <div className="flex min-w-0 flex-1 flex-col">
        <AppTopBar
          title={pageTitle}
          step={view === 'flow' ? (supplement.visible ? 'upload' : flow.step) : undefined}
          caseState={view === 'flow' && inCase ? flow.caseState : null}
          edits={flow.edits}
          savePhase={canEdit ? flow.save?.phase : undefined}
        />
        {auth.switched && (
          <div className="w-full max-w-6xl px-3 pt-6 sm:px-6">
            <Notice
              icon={<UserRoundCheck className="size-4" />}
              action={<NoticeLink onClick={auth.dismissSwitched}>知道了</NoticeLink>}
            >
              {auth.switched}
            </Notice>
          </div>
        )}

      {view === 'cases' ? (
        <PageBody>
          <MyCasesPage
            list={watch}
            assigned={assigned}
            savedVersion={flow.save?.version}
            onOpen={openCase}
            onReanalyze={flow.reanalyze}
            onBack={() => navigate('flow')}
          />
        </PageBody>
      ) : view === 'branches' ? (
        <PageBody>
          <BranchTablePage isAdmin={auth.isAdmin} onBack={() => setView('flow')} />
        </PageBody>
      ) : view === 'register' ? (
        <PageBody width="wide">
          <RegisterPage onOverdue={onRegisterLoaded} />
        </PageBody>
      ) : view === 'accounts' ? (
        <PageBody>
          <AccountsPage selfUsername={auth.username} onSelfChanged={auth.refresh} />
        </PageBody>
      ) : view === 'guide' ? (
        <PageBody>
          <GuidePage isAdmin={auth.isAdmin} />
        </PageBody>
      ) : (
      <PageBody width={flowWidth} dense={reviewLayout}>
        {/* 错误提示 */}
        {flow.error && (
          <Notice tone="error">{flow.error}</Notice>
        )}

        {/* 刷新后直接回到案件：正在取回，或网络等原因没取到 */}
        {flow.restoring === 'loading' && <CaseSkeleton />}
        {flow.restoring === 'failed' && (
          <div className="flex gap-2">
            <Button onClick={flow.retryRestore}>重试</Button>
            <Button variant="outline" onClick={() => setView('cases')}>查看我的案件</Button>
          </div>
        )}

        {flow.step === 'upload' && !flow.restoring && (
          <>
          <AssignedEntriesNotice
            entries={assigned.data?.entries ?? []}
            onOpen={() => navigate('cases')}
          />
          <UnfinishedCasesNotice
            cases={watch.cases}
            reload={watch.reload}
            onOpen={() => navigate('cases')}
          />
          <div className="grid items-start gap-6 lg:grid-cols-[1fr_300px]">
          <UploadStep
            draft={draft}
            onOpenBranches={() => navigate('branches')}
          />
          <div className="lg:sticky lg:top-[calc(var(--spacing-header)+1.5rem)]">
            <UploadGuide materials={draft.upload.session?.result.files ?? null} />
          </div>
          </div>
          </>
        )}

        <ConflictNotices notices={flow.conflicts} onDismiss={flow.dismissConflict} />
        {flow.step === 'processing' && flow.source && (
          <ProcessingStep
            source={flow.source}
            onDone={flow.loadCase}
            onNewCase={() => void leaveCase()}
            onOpenCases={() => navigate('cases')}
          />
        )}
        {flow.step === 'processing' && caseState?.status === 'failed' && (
          <FailedCase
            caseState={caseState}
            onReanalyze={() => flow.reanalyze(caseState.run_id)}
            onReupload={() => void leaveCase()}
          />
        )}

        {supplement.visible && flow.caseState && (
          <SupplementStep
            supplement={supplement}
            expiresAt={flow.caseState.expires_at}
            onBack={() => void closeSupplement()}
          />
        )}
        {rechoose.visible && caseState && (
          <ContractRechooseStep rechoose={rechoose} contracts={caseState.contract_options ?? []} />
        )}
        {(flow.step === 'review' || flow.step === 'preview') && !aside && caseState && (
          <CaseNotices caseState={caseState} save={flow.save} step={flow.step} />
        )}
        {flow.step === 'review' && flow.caseState && (
          // 补充材料、改选时只隐藏：断点里填了没提交的、选中的字段，返回后都还在
          <div className={aside ? 'hidden' : 'contents'}>
            <ReviewStep
              key={flow.caseSeq}
              caseState={flow.caseState}
              edits={flow.edits}
              onEditsChange={flow.setEdits}
              recheckOutcome={flow.recheckOutcome}
              onRecheckOutcome={flow.updateRecheckOutcome}
              onAnswer={flow.answer}
              onGenerate={flow.generate}
              onBack={() => void leaveCase()}
              onSupplement={flow.caseState.can_supplement ? supplement.enter : undefined}
              onRechoose={caseState?.contract_options?.length ? rechoose.enter : undefined}
            />
          </div>
        )}

        {flow.step === 'preview' && flow.complaint && (
          <PreviewStep
            complaint={flow.complaint}
            edits={flow.edits}
            onBack={flow.backToReview}
            onNewCase={() => void leaveCase()}
            caseSummary={watch.cases?.find((c) => c.run_id === flow.runId)}
            onDraftChanged={() => void reloadCases()}
          />
        )}
      </PageBody>
      )}
      </div>
    </div>
    <AnalysisNotices notices={watch.notices} onOpen={openCase} onDismiss={watch.dismiss} />
    {leaveDialog}
    </TooltipProvider>
  );
}
