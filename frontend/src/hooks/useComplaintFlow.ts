// 整体流程状态管理 hook：协调 upload → processing → review → preview 四步，以及案件的打开、自动保存与冲突处理（#359）。
// 案件和律师的修改都在后端：打开时取最新的，改了自动存；本标签页只记着正在做哪个案件，刷新后直接回来。
import { useCallback, useEffect, useRef, useState } from 'react';
import type { AnalysisSource } from '@/lib/analysis-source';
import { createAnalysisStarter } from '@/lib/analysis-starter';
import type { CaseState, Decisions, FlowStep, GeneratedComplaint, ParsedFile } from '@/lib/types';
import {
  CaseChangedError,
  CaseGoneError,
  fetchCase,
  generateComplaint,
  reanalyzeCase,
  resumeCase,
  saveCaseEdits,
} from '@/lib/api';
import { createAutoSave, openState } from '@/lib/auto-save';
import type { AutoSave, Edits, SaveResult, SaveState } from '@/lib/auto-save';
import { applyEditMap } from '@/lib/build-review-fields';
import {
  clearCaseSession,
  editsToMigrate,
  loadCaseSession,
  saveCaseSession,
  type SavedCaseSession,
} from '@/lib/case-session';
import {
  answerNotice,
  noticesAfterEdit,
  noticesAfterLoad,
  unresolvedLost,
  type ConflictNotice,
} from '@/lib/conflict-notice';
import { commitDraft } from '@/lib/draft';
import { setErrorContext } from '@/lib/error-report';
import { generateSaved } from '@/lib/generate-saved';
import type { RecheckOutcome, UpdateOutcome } from '@/lib/live-validations';
import {
  leaveRisk,
  replaceOpened,
  settleOpened,
  type LeaveRisk,
  type OpenedCase,
} from '@/lib/opened-case';
import { pageAccount } from '@/lib/page-account';

interface FlowState {
  step: FlowStep;
  source: AnalysisSource | null;
  caseState: CaseState | null; // agent 会话状态（含 run_id/pending，贯穿 analyze/resume）
  /** 每次从后端载入案件加一：审核页以它为 key 重新挂载，表格里不会留着上一份内容 */
  caseSeq: number;
  /** 律师的修改与保存情况；审核、预览阶段才有 */
  save: SaveState | null;
  /** 律师改字段后最近一次重算的结果：审核页卸载后还在，载入案件、重新分析、离开案件时随 initialState 清空（#541） */
  recheckOutcome: RecheckOutcome | null;
  complaint: GeneratedComplaint | null;
  /** 载入最新内容后的说明，见 lib/conflict-notice.ts */
  conflicts: ConflictNotice[];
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
  recheckOutcome: null,
  complaint: null,
  conflicts: [],
  restoring: null,
  error: null,
};

interface LoadOptions {
  conflict?: ConflictNotice | null;
  migrate?: Edits;
  /** 断点作答后接着用原来的审核页，不重新挂载：律师选的标签页等保持不变 */
  keepView?: boolean;
}

const stepFor = (cs: CaseState): FlowStep =>
  cs.status === 'analyzing' || cs.status === 'failed' ? 'processing' : 'review';

/**
 * owner：案件所属账号，换人时由 App 整个重新挂载；signedIn：当前能不能发请求（登录过期时为 false）；
 * onAnalyzing：有案件开始分析（首次、重新分析、答完断点），或作答被拒、别处已经在分析，律师离开了也要在结束时提醒；
 * supplementing 是那次分析的是不是补充材料（或改选本案合同）；
 * onUnsure：上面几种提交没成功或没收到答复，要向服务器核对到底开始了没有
 */
export function useComplaintFlow(
  owner: string | null,
  signedIn: boolean,
  onAnalyzing: (runId: string, supplementing?: boolean) => void,
  onUnsure: (runId?: string) => void,
) {
  // 页面打开时读一次：刷新前正在做的案件，直接回去
  const [saved] = useState(() => (signedIn ? loadCaseSession(owner) : null));
  const [state, setState] = useState<FlowState>(() =>
    saved?.runId
      ? { ...initialState, restoring: 'loading' }
      : saved?.analyzeKey
        ? { ...initialState, step: 'processing', source: { kind: 'key', analyzeKey: saved.analyzeKey } }
        : initialState,
  );
  // 打开的案件，只整个替换。放在 ref 里：等保存的途中可能载入了最新内容，等完要看到最新的，state 是等之前的
  const opened = useRef<(OpenedCase & { saver: AutoSave }) | null>(null);
  const setNotices = (notices: ConflictNotice[]) => {
    if (opened.current) opened.current = { ...opened.current, notices };
    setState((s) => ({ ...s, conflicts: notices }));
  };
  const updateRecheckOutcome = useCallback<UpdateOutcome>(
    (next) => setState((s) => ({ ...s, recheckOutcome: next(s.recheckOutcome) })),
    [],
  );
  const openSeq = useRef(0);
  // 页面内容每换一次加一：等受理时换过了，就不再转到进度页
  const pageSeq = useRef(0);
  // 升级前存在浏览器里、正在补存的修改：存上之前留在本标签页的记录里
  const migrating = useRef<Edits | null>(null);

  // 正在取回刷新前的案件：自动取回与离开前补存（settle）共用同一次请求
  const restoring = useRef<{ done: Promise<boolean>; ctrl: AbortController } | null>(null);
  const cancelRestore = () => {
    restoring.current?.ctrl.abort();
    restoring.current = null;
  };

  useEffect(
    () => () => {
      opened.current?.saver.stop();
      cancelRestore();
      openSeq.current++; // 还没打开的案件也不再打开
    },
    [],
  );
  // 因登录停下的保存：本人重新登录后接着存；在别的标签页登录回来的，切回本页时接着存
  useEffect(() => {
    if (!signedIn) return;
    const resume = () => opened.current?.saver.resume();
    resume();
    window.addEventListener('focus', resume);
    return () => window.removeEventListener('focus', resume);
  }, [signedIn]);

  /** 载入案件：换掉页面上原来的内容，按状态进入对应的步骤 */
  const loadCase = (cs: CaseState, options: LoadOptions = {}) => {
    pageSeq.current++;
    opened.current?.saver.stop();
    migrating.current = options.migrate ?? null;
    const { run_id: runId } = cs;
    const save = openState(cs.version, cs.edits, options.migrate);
    const saver = createAutoSave<CaseState>({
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
    const kept = opened.current?.runId === runId ? opened.current.notices : [];
    const conflicts = noticesAfterLoad(kept, cs, options.conflict);
    opened.current = { runId, saver, notices: conflicts };
    setState((s) => ({
      ...initialState,
      step: stepFor(cs),
      source:
        cs.status === 'analyzing' ? { kind: 'case', runId, supplementing: cs.supplementing } : null,
      caseState: cs,
      caseSeq: options.keepView ? s.caseSeq : s.caseSeq + 1,
      save,
      conflicts,
    }));
  };

  const fetchSaved = async (session: SavedCaseSession, signal: AbortSignal) => {
    try {
      const cs = await fetchCase(session.runId ?? '', signal);
      if (signal.aborted) return false;
      loadCase(cs, { migrate: editsToMigrate(session, cs) ?? undefined });
      return true;
    } catch (err) {
      if (signal.aborted) return false;
      const error = err instanceof Error ? err.message : '打开案件失败，请重试';
      const gone = err instanceof CaseGoneError;
      // 打不开了（到期、不存在）就从上传页开始；网络等原因则留着记录，让律师重试
      setState({ ...initialState, error, restoring: gone ? null : 'failed' });
      return gone;
    }
  };
  /** 取回刷新前的案件；返回是否有了结果（载入了，或已经打不开），还能再试的为 false */
  const restore = (session: SavedCaseSession): Promise<boolean> => {
    if (!restoring.current) {
      const ctrl = new AbortController();
      const done = fetchSaved(session, ctrl.signal).finally(() => {
        if (restoring.current?.ctrl === ctrl) restoring.current = null;
      });
      restoring.current = { done, ctrl };
    }
    return restoring.current.done;
  };
  useEffect(() => {
    if (state.restoring !== 'loading' || !saved) return;
    void restore(saved);
    return cancelRestore;
    // eslint-disable-next-line react-hooks/exhaustive-deps -- 只在开始取回时执行一次
  }, [state.restoring]);

  // 记下正在做的案件。只在 effect 里写：换人后上一个人迟到的结果落在已卸载的组件上，写不进来
  const runId =
    state.caseState?.run_id ?? (state.source?.kind === 'case' ? state.source.runId : undefined);
  const analyzeKey = state.source?.kind === 'key' ? state.source.analyzeKey : null;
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

  /** 案件还没取回来，升级前存在本标签页的修改就还没补存；换成别的案件会丢 */
  const holdsOldEdits = () =>
    state.restoring !== null && opened.current === null && Boolean(saved?.edits);

  /** 离开当前案件前都走这一个检查：存完修改，返回还有什么会丢，null 表示可以离开 */
  const settle = async (cancelled = () => false): Promise<LeaveRisk | null> => {
    if (saved && holdsOldEdits() && !(await restore(saved))) return { reason: 'edits' };
    return settleOpened({ current: () => opened.current, collectDraft: commitDraft, cancelled });
  };

  /**
   * 从「我的案件」打开，返回打开了没有；失败抛中文错误，页面上原来的案件不动。
   * 接连点了几个只打开最后点的，离开列表页（cancelOpen）就不再打开。
   */
  const openCase = async (
    id: string,
    confirmDiscard: (risk: LeaveRisk) => Promise<boolean>,
  ): Promise<boolean> => {
    const seq = ++openSeq.current;
    const cancelled = () => seq !== openSeq.current;
    const outcome = await replaceOpened({
      id,
      current: () => opened.current,
      settle: () => settle(cancelled),
      confirmDiscard,
      fetchCase,
      cancelled,
    });
    if (outcome.type === 'open') loadCase(outcome.caseState);
    return outcome.type !== 'left';
  };

  const [starter] = useState(createAnalysisStarter);
  const showProgress = (id: string, supplementing = false) =>
    setState((s) => ({
      ...initialState,
      caseSeq: s.caseSeq,
      step: 'processing',
      source: { kind: 'case', runId: id, supplementing },
    }));

  /** 开始分析上传好的材料：受理了才进进度页，没受理抛中文原因，材料留在上传页 */
  const startAnalysis = async (files: ParsedFile[]): Promise<void> => {
    const seq = ++pageSeq.current;
    const id = await starter(files).catch((err: unknown) => {
      onUnsure();
      throw err;
    });
    onAnalyzing(id);
    if (seq === pageSeq.current) showProgress(id);
  };

  /** 案件又开始分析了（重新分析、补充材料、改选本案合同）：页面上正开着它就转到进度页 */
  const showRestarted = (id: string, supplementing = false) => {
    if (opened.current?.runId !== id) return;
    opened.current.saver.stop();
    opened.current = null;
    showProgress(id, supplementing);
  };

  /** 重新分析一个分析失败的案件，受理后返回；不能重新分析时抛中文原因 */
  const reanalyze = async (id: string): Promise<void> => {
    const finished = await reanalyzeCase(id).catch((err: unknown) => {
      onUnsure();
      throw err;
    });
    if (!finished) {
      onAnalyzing(id);
      showRestarted(id);
    } else if (opened.current?.runId === id) loadCase(finished);
  };

  /** 回答断点；没被接受（已经回答过、或上一次回答还在处理）时载入最新内容，说明这次的选择有没有生效 */
  const answer = async (decisions: Decisions) => {
    const saver = opened.current?.saver;
    const cs = state.caseState;
    if (!cs || !saver) return;
    const { version } = saver.state();
    onAnalyzing(cs.run_id); // 回答后接着分析：律师离开了，结束时也要提醒
    try {
      const next = await resumeCase(cs.run_id, decisions, version);
      if (opened.current?.saver !== saver) return;
      setNotices(noticesAfterEdit(opened.current.notices, {}, decisions)); // 这次回答的字段已经生效
      loadCase(next, { keepView: true });
    } catch (err) {
      if (!(err instanceof CaseChangedError)) onUnsure(cs.run_id);
      // 别处已经又开始分析，可能是在补充材料：改等那一次
      else if (err.latest.status === 'analyzing') onAnalyzing(cs.run_id, err.latest.supplementing);
      if (opened.current?.saver !== saver) return;
      if (!(err instanceof CaseChangedError)) throw err;
      loadCase(err.latest, { conflict: answerNotice({ version, decisions }, err.latest) });
    }
  };

  /** 生成起诉状并进入预览；没存上、没生效的说明留着，律师处理了才去掉 */
  const generate = async () => {
    const saver = opened.current?.saver;
    const cs = state.caseState;
    if (!cs || !saver) return;
    const result = await generateSaved({
      saver,
      isCurrent: () => opened.current?.saver === saver,
      collectDraft: commitDraft,
      request: (edits, version) =>
        generateComplaint(applyEditMap(cs.extracted_fields, edits), cs.run_id, version),
    });
    if (result.type === 'left') return;
    if (result.type === 'changed') {
      loadCase(result.latest, { conflict: { kind: 'edits', lost: {} } });
      return;
    }
    const { complaint, version } = result;
    commitDraft(); // 等待期间律师还能改：换到预览页之前，正在输入的先收下
    setState((s) => ({
      ...s,
      step: 'preview',
      complaint,
      caseState: s.caseState && {
        ...s.caseState,
        status: 'generated',
        generated_version: version,
        generated_before_supplement: false,
      },
    }));
  };

  return {
    ...state,
    /** 律师在审核页改过的字段（字段 key → 改后的值） */
    edits: state.save?.local ?? {},
    setEdits: (edits: Edits) => {
      if (!opened.current) return;
      const { saver, notices } = opened.current;
      const before = saver.state().local;
      saver.update(edits);
      setNotices(noticesAfterEdit(notices, before, edits));
    },
    updateRecheckOutcome,
    /** 页面上的案件；还没受理、没打开时为空 */
    runId,
    startAnalysis,
    reanalyze,
    showRestarted,
    loadCase: (cs: CaseState, conflict?: ConflictNotice) => loadCase(cs, { conflict }),
    /** 页面内容换没换过（载入最新内容、打开别的案件、离开）：换一次变一次，等待途中也能看到最新的 */
    pageId: () => pageSeq.current,
    /** 此刻打开的案件 */
    openedId: () => opened.current?.runId ?? null,
    /** 给打开的案件加一条说明，同一种的只留一条 */
    addConflict: (notice: ConflictNotice) =>
      setNotices([...(opened.current?.notices ?? []).filter((n) => n.kind !== notice.kind), notice]),
    /** 打开的案件此刻的版本：等保存之后要取最新的，state 是等之前的 */
    currentVersion: () => opened.current?.saver.state().version ?? null,
    openCase,
    /** 离开「我的案件」页：还没取回的案件不再打开，免得换掉律师正在看、正在改的内容 */
    cancelOpen: () => {
      openSeq.current++;
    },
    retryRestore: () => setState({ ...initialState, restoring: 'loading' }),
    answer,
    generate,
    backToReview: () => setState((s) => ({ ...s, step: 'review' })),
    dismissConflict: (notice: ConflictNotice) =>
      setNotices((opened.current?.notices ?? []).filter((n) => n !== notice)),
    /** 律师选了「仍要离开」：没生效的内容不要了，不再提醒 */
    discardLost: () => {
      const notices = opened.current?.notices ?? [];
      const lost: ConflictNotice[] = unresolvedLost(notices);
      setNotices(notices.filter((n) => !lost.includes(n)));
    },
    settle: () => settle(),
    /** 此刻离开会不会丢内容（刷新、关标签页时来不及等保存） */
    hasUnsaved: () => {
      commitDraft();
      return holdsOldEdits() || leaveRisk(opened.current) !== null;
    },
    /** 离开当前案件，回到上传页；案件仍在「我的案件」里 */
    reset: () => {
      pageSeq.current++;
      opened.current?.saver.stop();
      opened.current = null;
      setState((s) => ({ ...initialState, caseSeq: s.caseSeq }));
    },
  };
}
