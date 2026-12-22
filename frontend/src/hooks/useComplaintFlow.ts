// 整体流程状态管理 hook：协调 upload → processing → review → preview 四步，以及案件的打开、自动保存与冲突处理（#359）。
// 案件和律师的修改都在后端：打开时取最新的，改了自动存；本标签页只记着正在做哪个案件，刷新后直接回来。
import { useEffect, useRef, useState } from 'react';
import type { CaseState, ExtractedFields, FlowStep, UploadResponse } from '@/lib/types';
import {
  CaseChangedError,
  CaseGoneError,
  fetchCase,
  generateComplaint,
  resumeCase,
  saveCaseEdits,
} from '@/lib/api';
import { createAutoSave, losesEdits, openState } from '@/lib/auto-save';
import type { AutoSave, Edits, SaveResult, SaveState } from '@/lib/auto-save';
import {
  clearCaseSession,
  editsToMigrate,
  loadCaseSession,
  saveCaseSession,
  type SavedCaseSession,
} from '@/lib/case-session';
import { setErrorContext } from '@/lib/error-report';
import { LOGIN_REQUIRED_EVENT, pageAccount } from '@/lib/page-account';
import { newRequestKey } from '@/lib/request-key';

/** 处理页在等什么：刚上传的材料、刷新前就在跑的分析（凭请求编号接回）、从「我的案件」打开的分析中的案件 */
export type AnalysisSource =
  | { kind: 'upload'; analyzeKey: string; uploadResult: UploadResponse; internetAllowed: boolean }
  | { kind: 'key'; analyzeKey: string }
  | { kind: 'case'; runId: string };

/** 载入最新内容后的说明：edits 是修改没存上（列出哪些），answered 是断点已在别处回答 */
export type ConflictNotice = { kind: 'edits'; lost: Edits } | { kind: 'answered' };

interface FlowState {
  step: FlowStep;
  source: AnalysisSource | null;
  caseState: CaseState | null; // agent 会话状态（含 run_id/pending，贯穿 analyze/resume）
  /** 每次从后端载入案件加一：审核页以它为 key 重新挂载，表格里不会留着上一份内容 */
  caseSeq: number;
  /** 律师的修改与保存情况；审核、预览阶段才有 */
  save: SaveState | null;
  complaintText: string | null;
  conflict: ConflictNotice | null;
  /** 刷新后正在取回案件；failed 是网络等原因没取到，可以重试 */
  restoring: 'loading' | 'failed' | null;
  error: string | null;
}

const initialState: FlowState = {
  step: 'upload',
  source: null,
  caseState: null,
  caseSeq: 0,
  save: null,
  complaintText: null,
  conflict: null,
  restoring: null,
  error: null,
};

interface LoadOptions {
  conflict?: ConflictNotice;
  migrate?: Edits;
  /** 断点作答后接着用原来的审核页，不重新挂载：律师选的标签页等保持不变 */
  keepView?: boolean;
}

/** 正在输入、还没确认的内容先交出来：字段编辑框失去焦点即确认 */
function commitDraft(): void {
  if (document.activeElement instanceof HTMLTextAreaElement) document.activeElement.blur();
}

const stepFor = (cs: CaseState): FlowStep =>
  cs.status === 'analyzing' || cs.status === 'failed' ? 'processing' : 'review';

/** owner：案件所属账号，换人时由 App 整个重新挂载；signedIn：当前能不能发请求（登录过期时为 false） */
export function useComplaintFlow(owner: string | null, signedIn: boolean) {
  // 页面打开时读一次：刷新前正在做的案件，直接回去
  const [saved] = useState(() => (signedIn ? loadCaseSession(owner) : null));
  const [state, setState] = useState<FlowState>(() =>
    saved?.runId
      ? { ...initialState, restoring: 'loading' }
      : saved?.analyzeKey
        ? { ...initialState, step: 'processing', source: { kind: 'key', analyzeKey: saved.analyzeKey } }
        : initialState,
  );
  const saver = useRef<AutoSave | null>(null);
  const openSeq = useRef(0);
  // 升级前存在浏览器里、正在补存的修改：存上之前留在本标签页的记录里
  const migrating = useRef<Edits | null>(null);

  useEffect(() => () => saver.current?.stop(), []);
  // 因登录停下的保存：本人重新登录后接着存；在别的标签页登录回来的，切回本页时接着存
  useEffect(() => {
    if (!signedIn) return;
    const resume = () => saver.current?.resume();
    resume();
    window.addEventListener('focus', resume);
    return () => window.removeEventListener('focus', resume);
  }, [signedIn]);
  useEffect(() => {
    window.addEventListener(LOGIN_REQUIRED_EVENT, commitDraft); // 切到登录页前，正在输入的内容先记下
    return () => window.removeEventListener(LOGIN_REQUIRED_EVENT, commitDraft);
  }, []);

  /** 载入案件：换掉页面上原来的内容，按状态进入对应的步骤 */
  const loadCase = (cs: CaseState, options: LoadOptions = {}) => {
    saver.current?.stop();
    migrating.current = options.migrate ?? null;
    const { run_id: runId } = cs;
    const save = openState(cs.version, cs.edits, options.migrate);
    const current = createAutoSave<CaseState>({
      initial: save,
      // 登录已过期或换了人：不发送，等本人重新登录（resume）
      send: async (version, edits): Promise<SaveResult<CaseState>> =>
        pageAccount() === owner ? saveCaseEdits(runId, version, edits) : { type: 'login' },
      onChange: (next) => {
        if (next.phase === 'saved') migrating.current = null;
        setState((s) => ({ ...s, save: next }));
      },
      onConflict: (latest, lost) => loadCase(latest, { conflict: { kind: 'edits', lost } }),
      collectDraft: commitDraft,
    });
    saver.current = current;
    setState((s) => ({
      ...initialState,
      step: stepFor(cs),
      source: cs.status === 'analyzing' ? { kind: 'case', runId } : null,
      caseState: cs,
      caseSeq: options.keepView ? s.caseSeq : s.caseSeq + 1,
      save,
      conflict: options.conflict ?? null,
    }));
  };

  const restore = async (session: SavedCaseSession, signal: AbortSignal) => {
    try {
      const cs = await fetchCase(session.runId ?? '', signal);
      if (!signal.aborted) loadCase(cs, { migrate: editsToMigrate(session, cs) ?? undefined });
    } catch (err) {
      if (signal.aborted) return;
      const error = err instanceof Error ? err.message : '打开案件失败，请重试';
      // 打不开了（到期、不存在）就从上传页开始；网络等原因则留着记录，让律师重试
      setState({ ...initialState, error, restoring: err instanceof CaseGoneError ? null : 'failed' });
    }
  };
  useEffect(() => {
    if (state.restoring !== 'loading' || !saved) return;
    const ctrl = new AbortController();
    void restore(saved, ctrl.signal);
    return () => ctrl.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps -- 只在开始取回时执行一次
  }, [state.restoring]);

  // 记下正在做的案件。只在 effect 里写：换人后上一个人迟到的结果落在已卸载的组件上，写不进来
  const runId =
    state.caseState?.run_id ?? (state.source?.kind === 'case' ? state.source.runId : undefined);
  const analyzeKey = state.source && 'analyzeKey' in state.source ? state.source.analyzeKey : null;
  const pendingMigration = state.save?.phase === 'saved' ? null : migrating.current;
  useEffect(() => {
    if (state.restoring || !signedIn) return;
    if (runId || analyzeKey) {
      const edits = pendingMigration;
      saveCaseSession({ owner, runId: runId ?? null, analyzeKey: runId ? null : analyzeKey, edits });
    } else clearCaseSession();
  }, [owner, signedIn, state.restoring, runId, analyzeKey, pendingMigration]);
  // 前端报错上报带上所在步骤与会话编号（不带任何字段取值）
  useEffect(() => {
    setErrorContext(state.step, runId);
  }, [state.step, runId]);

  /** 从「我的案件」打开；失败抛中文错误，页面上原来的案件不动 */
  const openCase = async (id: string) => {
    const seq = ++openSeq.current;
    const cs = await fetchCase(id);
    if (seq === openSeq.current) loadCase(cs); // 接连点了几个：只打开最后点的
  };

  /** 回答断点；已在别处回答过时载入最新内容 */
  const answer = async (decisions: Record<string, string | null>) => {
    const current = saver.current;
    const cs = state.caseState;
    if (!cs || !current) return;
    try {
      const next = await resumeCase(cs.run_id, decisions, current.state().version);
      if (saver.current === current) loadCase(next, { keepView: true });
    } catch (err) {
      if (saver.current !== current) return;
      if (!(err instanceof CaseChangedError)) throw err;
      loadCase(err.latest, { conflict: { kind: 'answered' } });
    }
  };

  /** 生成起诉状：先等修改全部存上；fields 在存完后才取，和提交的版本一致 */
  const generate = async (fields: () => ExtractedFields) => {
    const current = saver.current;
    const cs = state.caseState;
    if (!cs || !current) return;
    if (!(await current.flush())) {
      if (saver.current !== current) return; // 别处改过，已载入最新内容
      throw new Error('有修改还没存上，暂时没有生成，请稍后再试');
    }
    const { version } = current.state();
    try {
      const { complaint_text: complaintText } = await generateComplaint(fields(), cs.run_id, version);
      if (saver.current !== current) return;
      setState((s) => ({
        ...s,
        step: 'preview',
        complaintText,
        conflict: null,
        caseState: s.caseState && { ...s.caseState, status: 'generated', generated_version: version },
      }));
    } catch (err) {
      if (saver.current !== current) return;
      if (!(err instanceof CaseChangedError)) throw err;
      loadCase(err.latest, { conflict: { kind: 'edits', lost: {} } });
    }
  };

  return {
    ...state,
    /** 律师在审核页改过的字段（字段 key → 改后的值） */
    edits: state.save?.local ?? {},
    setEdits: (edits: Edits) => saver.current?.update(edits),
    /** 新上传的材料：新的分析请求，换一个请求编号（联网开关也算在请求内容里） */
    startAnalysis: (uploadResult: UploadResponse, internetAllowed: boolean) => {
      const source: AnalysisSource = {
        kind: 'upload',
        analyzeKey: newRequestKey(),
        uploadResult,
        internetAllowed,
      };
      setState((s) => ({ ...initialState, caseSeq: s.caseSeq, step: 'processing', source }));
    },
    loadCase: (cs: CaseState) => loadCase(cs),
    openCase,
    retryRestore: () => setState({ ...initialState, restoring: 'loading' }),
    answer,
    generate,
    backToReview: () => setState((s) => ({ ...s, step: 'review' })),
    dismissConflict: () => setState((s) => ({ ...s, conflict: null })),
    /** 等修改全部存上；没有打开的案件也算存好了 */
    flush: async () => {
      commitDraft();
      const current = saver.current;
      if (!current || !losesEdits(current.state())) return true;
      return (await current.flush()) || !losesEdits(current.state());
    },
    /** 此刻离开会不会丢修改 */
    hasUnsaved: () => {
      commitDraft();
      return saver.current !== null && losesEdits(saver.current.state());
    },
    /** 离开当前案件，回到上传页；案件仍在「我的案件」里 */
    reset: () => {
      saver.current?.stop();
      saver.current = null;
      setState((s) => ({ ...initialState, caseSeq: s.caseSeq }));
    },
  };
}
