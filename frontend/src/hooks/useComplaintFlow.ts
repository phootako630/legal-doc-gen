// 整体流程状态管理 hook：协调 upload → processing → review → preview 四步，以及案件的打开、自动保存与冲突处理（#359）。
// 案件和律师的修改都在后端：打开时取最新的，改了自动存；本标签页只记着正在做哪个案件，刷新后直接回来。
import { useEffect, useRef, useState } from 'react';
import type { AnalysisSource } from '@/lib/analysis-source';
import type { CaseState, FlowStep, UploadResponse } from '@/lib/types';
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
  type LostNotice,
} from '@/lib/conflict-notice';
import { commitDraft } from '@/lib/draft';
import { setErrorContext } from '@/lib/error-report';
import { generateSaved } from '@/lib/generate-saved';
import { pageAccount } from '@/lib/page-account';
import { newRequestKey } from '@/lib/request-key';

interface FlowState {
  step: FlowStep;
  source: AnalysisSource | null;
  caseState: CaseState | null; // agent 会话状态（含 run_id/pending，贯穿 analyze/resume）
  /** 每次从后端载入案件加一：审核页以它为 key 重新挂载，表格里不会留着上一份内容 */
  caseSeq: number;
  /** 律师的修改与保存情况；审核、预览阶段才有 */
  save: SaveState | null;
  complaintText: string | null;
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
  complaintText: null,
  conflicts: [],
  restoring: null,
  error: null,
};

/** 离开当前案件会丢什么：edits 有修改没存上；lost 在别处改过，没生效的内容只列在说明里，律师还没处理 */
export type LeaveRisk = { reason: 'edits' } | { reason: 'lost'; notices: LostNotice[] };

interface LoadOptions {
  conflict?: ConflictNotice | null;
  migrate?: Edits;
  /** 断点作答后接着用原来的审核页，不重新挂载：律师选的标签页等保持不变 */
  keepView?: boolean;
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
  // 打开的案件与它的说明，和 saver 一起换：等保存的途中可能载入了最新内容，等完要看到最新的，state 是等之前的
  const openedId = useRef<string | null>(null);
  const notices = useRef<ConflictNotice[]>([]);
  const setNotices = (next: ConflictNotice[]) => {
    notices.current = next;
    setState((s) => ({ ...s, conflicts: next }));
  };
  const openSeq = useRef(0);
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
      saver.current?.stop();
      cancelRestore();
      openSeq.current++; // 还没打开的案件也不再打开
    },
    [],
  );
  // 因登录停下的保存：本人重新登录后接着存；在别的标签页登录回来的，切回本页时接着存
  useEffect(() => {
    if (!signedIn) return;
    const resume = () => saver.current?.resume();
    resume();
    window.addEventListener('focus', resume);
    return () => window.removeEventListener('focus', resume);
  }, [signedIn]);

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
    const kept = openedId.current === runId ? notices.current : [];
    const conflicts = noticesAfterLoad(kept, cs, options.conflict);
    openedId.current = runId;
    notices.current = conflicts;
    setState((s) => ({
      ...initialState,
      step: stepFor(cs),
      source: cs.status === 'analyzing' ? { kind: 'case', runId } : null,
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

  /** 案件还没取回来，升级前存在本标签页的修改就还没补存；换成别的案件会丢 */
  const holdsOldEdits = () =>
    state.restoring !== null && saver.current === null && Boolean(saved?.edits);

  /** 打开的案件此刻离开会丢什么，不等保存 */
  const riskNow = (): LeaveRisk | null => {
    if (saver.current && losesEdits(saver.current.state())) return { reason: 'edits' };
    const lost = unresolvedLost(notices.current);
    return lost.length > 0 ? { reason: 'lost', notices: lost } : null;
  };

  /**
   * 离开当前案件前都走这一个检查：存完修改，返回还有什么会丢，null 表示可以离开。
   * 等保存时律师还能接着改，保存也可能因别处改过而载入最新内容，所以每存完一次都重新看，不沿用等之前的判断。
   * 已经不离开了（cancelled）就停下：再收下正在输入的，会打断律师。
   */
  const settle = async (cancelled = () => false): Promise<LeaveRisk | null> => {
    if (saved && holdsOldEdits() && !(await restore(saved))) return { reason: 'edits' };
    for (;;) {
      if (cancelled()) return null;
      commitDraft();
      const risk = riskNow();
      const current = saver.current;
      if (risk?.reason !== 'edits' || !current) return risk;
      const stored = await current.flush();
      // 没存上而 saver 没换：真的存不上；换了是载入了最新内容，再看一遍
      if (!stored && saver.current === current) return riskNow();
    }
  };

  /**
   * 从「我的案件」打开，返回打开了没有；失败抛中文错误，页面上原来的案件不动。
   * 每等一步都核对：接连点了几个只打开最后点的，离开列表页（cancelOpen）就不再打开。
   * confirmDiscard 在原来的案件有内容会丢时问律师，返回是否放弃；打开的就是它时内容还在，不用问。
   */
  const openCase = async (
    id: string,
    confirmDiscard: (risk: LeaveRisk) => Promise<boolean>,
  ): Promise<boolean> => {
    const seq = ++openSeq.current;
    const cancelled = () => seq !== openSeq.current;
    let discarded = false;
    const mayReplace = async () => {
      const risk = discarded ? null : await settle(cancelled);
      if (cancelled()) return false;
      if (!risk || openedId.current === id) return true;
      discarded = await confirmDiscard(risk);
      return discarded && !cancelled();
    };
    if (!(await mayReplace())) return false;
    // 就是页面上这个、还有修改没存上：不重新载入，留着接着重试
    if (openedId.current === id && riskNow()?.reason === 'edits') return true;
    const cs = await fetchCase(id);
    if (!(await mayReplace())) return false; // 取案件要等一会儿，载入前再看一次
    loadCase(cs);
    return true;
  };

  /** 回答断点；没被接受（已经回答过、或上一次回答还在处理）时载入最新内容，说明这次的选择有没有生效 */
  const answer = async (decisions: Record<string, string | null>) => {
    const current = saver.current;
    const cs = state.caseState;
    if (!cs || !current) return;
    const { version } = current.state();
    try {
      const next = await resumeCase(cs.run_id, decisions, version);
      if (saver.current !== current) return;
      notices.current = noticesAfterEdit(notices.current, {}, decisions); // 这次回答的字段已经生效
      loadCase(next, { keepView: true });
    } catch (err) {
      if (saver.current !== current) return;
      if (!(err instanceof CaseChangedError)) throw err;
      loadCase(err.latest, { conflict: answerNotice({ version, decisions }, err.latest) });
    }
  };

  /** 生成起诉状并进入预览；没存上、没生效的说明留着，律师处理了才去掉 */
  const generate = async () => {
    const current = saver.current;
    const cs = state.caseState;
    if (!cs || !current) return;
    const result = await generateSaved({
      saver: current,
      isCurrent: () => saver.current === current,
      collectDraft: commitDraft,
      request: async (edits, version) => {
        const fields = applyEditMap(cs.extracted_fields, edits);
        return (await generateComplaint(fields, cs.run_id, version)).complaint_text;
      },
    });
    if (result.type === 'left') return;
    if (result.type === 'changed') {
      loadCase(result.latest, { conflict: { kind: 'edits', lost: {} } });
      return;
    }
    const { complaintText, version } = result;
    commitDraft(); // 等待期间律师还能改：换到预览页之前，正在输入的先收下
    setState((s) => ({
      ...s,
      step: 'preview',
      complaintText,
      caseState: s.caseState && { ...s.caseState, status: 'generated', generated_version: version },
    }));
  };

  return {
    ...state,
    /** 律师在审核页改过的字段（字段 key → 改后的值） */
    edits: state.save?.local ?? {},
    setEdits: (edits: Edits) => {
      const before = saver.current?.state().local ?? {};
      saver.current?.update(edits);
      setNotices(noticesAfterEdit(notices.current, before, edits));
    },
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
    /** 离开「我的案件」页：还没取回的案件不再打开，免得换掉律师正在看、正在改的内容 */
    cancelOpen: () => {
      openSeq.current++;
    },
    retryRestore: () => setState({ ...initialState, restoring: 'loading' }),
    answer,
    generate,
    backToReview: () => setState((s) => ({ ...s, step: 'review' })),
    dismissConflict: (notice: ConflictNotice) =>
      setNotices(notices.current.filter((n) => n !== notice)),
    /** 律师选了「仍要离开」：没生效的内容不要了，不再提醒 */
    discardLost: () => {
      const lost: ConflictNotice[] = unresolvedLost(notices.current);
      setNotices(notices.current.filter((n) => !lost.includes(n)));
    },
    settle: () => settle(),
    /** 此刻离开会不会丢内容（刷新、关标签页时来不及等保存） */
    hasUnsaved: () => {
      commitDraft();
      return holdsOldEdits() || riskNow() !== null;
    },
    /** 离开当前案件，回到上传页；案件仍在「我的案件」里 */
    reset: () => {
      saver.current?.stop();
      saver.current = null;
      openedId.current = null;
      notices.current = [];
      setState((s) => ({ ...initialState, caseSeq: s.caseSeq }));
    },
  };
}
