// 盯着本人的案件（#373）：保存「我的案件」列表，分析结束时提醒律师。页面上只有一份，各页共用。
// 列表接口要读每个案件的进度，案件多时要一两秒：平时只查分析中的那几个跑完没有，有跑完的才重新取一次列表；
// 没有案件在分析就什么都不查。列表没取到时隔一会儿再取，直到取到：没有列表就不知道有没有案件在分析。
import type { CaseSummary, LlmProgress } from './types';

/** 查分析中的案件跑完没有的间隔（毫秒） */
export const WATCH_MS = 3000;
/** 列表没取到：隔久一点再取。一次都没取到过的按 WATCH_MS，那时还不知道有哪些在分析 */
export const RETRY_MS = 15_000;

/** 要提醒的案件。supplement_failed 在律师回答断点后仍为真，要另记这次等的是不是补充材料（或改选本案合同）（#625） */
export interface CaseNotice extends CaseSummary {
  waitedSupplement: boolean;
}

export interface CaseWatchState {
  /** 还没取到过为 null */
  cases: CaseSummary[] | null;
  loading: boolean;
  /** 最近一次取列表失败的原因 */
  error: string | null;
  /** 分析结束、律师还没打开也没关掉的案件，先结束的在前 */
  notices: CaseNotice[];
}

export const EMPTY_WATCH: CaseWatchState = { cases: null, loading: false, error: null, notices: [] };

interface CaseWatchOptions {
  fetchCases: (signal: AbortSignal) => Promise<CaseSummary[]>;
  /** 查不到（断网等）为 null */
  fetchProgress: (runId: string, signal: AbortSignal) => Promise<LlmProgress | null>;
  onChange: (state: CaseWatchState) => void;
}

export interface CaseWatch {
  /** 本人登录着：取一次列表，接着盯还在分析的（刷新页面前发起的也在内） */
  start: () => void;
  /** 退出、登录过期、换人：立即停下，清掉提醒与名称；没来得及看的，本人重新登录后再提醒 */
  stop: () => void;
  reload: () => Promise<void>;
  /** 有案件开始分析：首次、重新分析、答完断点；补充材料、改选本案合同的 supplementing 为 true */
  track: (runId: string, supplementing?: boolean) => void;
  /**
   * 提交没成功、或没收到答复（断网、出错）：不知道分析开始了没有，重新取列表，以服务器为准。
   * runId 是作答没成功的案件：律师还在它那一页，已经看到报错，没在分析就不再提醒；离开了的照样提醒
   */
  recheck: (runId?: string) => void;
  /** 律师正看着哪个案件（没有为 null）：不提醒它；finished 是已经分析完、内容就在眼前，不用再提醒 */
  show: (runId: string | null, finished: boolean) => void;
  dismiss: (runId: string) => void;
}

export function createCaseWatch(options: CaseWatchOptions): CaseWatch {
  let state = EMPTY_WATCH;
  /** 分析中、结束后要提醒的案件 → 这次是不是补充材料（或改选本案合同） */
  const tracked = new Map<string, boolean>();
  let shown: string | null = null;
  let session: AbortController | null = null;
  let timer: ReturnType<typeof setTimeout> | undefined;
  let latest = 0;

  const set = (next: Partial<CaseWatchState>) => {
    state = { ...state, ...next };
    options.onChange(state);
  };

  // 正看着的由那一页自己查进度
  const waiting = () => [...tracked.keys()].filter((id) => id !== shown);

  const schedule = (delay = WATCH_MS) => {
    clearTimeout(timer);
    const due = state.error !== null || waiting().length > 0;
    if (session && due) timer = setTimeout(() => void poll(), delay);
  };

  const poll = async () => {
    const signal = session?.signal;
    if (!signal) return;
    if (state.error !== null) return reload();
    const progress = await Promise.all(waiting().map((id) => options.fetchProgress(id, signal)));
    if (signal.aborted) return;
    if (progress.some((p) => p?.active === false)) await reload();
    else schedule();
  };

  /** 对照刚取到的列表：before 是取之前就在盯的，取的途中才发起的可能不在这份列表里 */
  const settle = (cases: CaseSummary[], before: Map<string, boolean>) => {
    const byId = new Map(cases.map((c) => [c.run_id, c]));
    const ended: CaseNotice[] = [];
    for (const [id, waitedSupplement] of before) {
      const found = byId.get(id);
      if (id === shown || found?.status === 'analyzing') continue;
      if (tracked.delete(id) && found) ended.push({ ...found, waitedSupplement }); // 已到期清除的不在列表里，不用提醒
    }
    for (const c of cases) {
      if (c.status !== 'analyzing') continue;
      // 取的途中又发起的，以发起时记下的为准
      if (tracked.has(c.run_id) && tracked.get(c.run_id) !== before.get(c.run_id)) continue;
      tracked.set(c.run_id, c.supplementing ?? false);
    }
    // 名称、状态以最新的列表为准：别处改过名称、重新分析了的，提醒跟着变
    const kept = state.notices.flatMap((n) => {
      const found = byId.get(n.run_id);
      if (!found) return [];
      // 补充材料（或改选本案合同）没成功、停在断点的，后来不在断点了：在别处答完了，最近一次分析不是它。一时读不出的不算
      const answered = n.status === 'pending' && !['pending', 'unreadable'].includes(found.status);
      return { ...found, waitedSupplement: n.waitedSupplement && !answered };
    });
    const notices = [...kept, ...ended].filter((c) => !tracked.has(c.run_id));
    set({ cases, loading: false, error: null, notices });
  };

  const reload = async () => {
    const signal = session?.signal;
    if (!signal) return;
    // 先后发出的请求不一定按顺序返回：只用最后一次的结果
    const seq = ++latest;
    const before = new Map(tracked);
    set({ loading: true });
    try {
      const cases = await options.fetchCases(signal);
      if (signal.aborted || seq !== latest) return;
      settle(cases, before);
      schedule();
    } catch (err) {
      if (signal.aborted || seq !== latest) return;
      set({ loading: false, error: err instanceof Error ? err.message : '读取案件列表失败' });
      schedule(state.cases === null ? WATCH_MS : RETRY_MS);
    }
  };

  return {
    start: () => {
      if (session) return;
      session = new AbortController();
      void reload();
    },
    stop: () => {
      session?.abort();
      session = null;
      clearTimeout(timer);
      for (const n of state.notices) tracked.set(n.run_id, n.waitedSupplement);
      set(EMPTY_WATCH);
    },
    reload,
    track: (runId, supplementing = false) => {
      tracked.set(runId, supplementing);
      set({ notices: state.notices.filter((n) => n.run_id !== runId) });
      schedule();
    },
    recheck: (runId) => {
      if (runId && runId === shown) tracked.delete(runId);
      void reload();
    },
    show: (runId, finished) => {
      const moved = shown !== runId;
      shown = runId;
      if (runId && finished) {
        tracked.delete(runId);
        if (state.notices.some((n) => n.run_id === runId)) {
          set({ notices: state.notices.filter((n) => n.run_id !== runId) });
        }
      }
      if (moved) schedule();
    },
    dismiss: (runId) => set({ notices: state.notices.filter((n) => n.run_id !== runId) }),
  };
}

export interface NoticeText {
  title: string;
  detail: string;
  tone: 'done' | 'ask' | 'failed';
}

/** 提醒的文案：完成、等您选择、失败各不相同 */
export function noticeText(c: CaseNotice): NoticeText {
  // 案件回到重新分析之前的样子，状态仍是「待核对」等，不能说成分析完成
  if (c.waitedSupplement && c.supplement_failed && c.failed_contract_choice) {
    const detail = '案件仍按原来的选择，打开后可以再试';
    return { title: '改选本案合同没有分析成功', detail, tone: 'failed' };
  }
  if (c.waitedSupplement && c.supplement_failed) {
    const detail = '案件还是补充前的样子，打开后可以再试';
    return { title: '补充的材料没有分析成功', detail, tone: 'failed' };
  }
  switch (c.status) {
    case 'pending':
      return { title: '有问题等您选择', detail: '回答后系统接着分析', tone: 'ask' };
    case 'failed': {
      const detail = c.can_reanalyze ? '打开后可以重新分析' : '请重新上传材料';
      return { title: '分析失败', detail, tone: 'failed' };
    }
    case 'unreadable':
      return { title: '分析已结束', detail: '打开看看结果', tone: 'done' };
    default:
      return { title: '分析完成', detail: '可以核对了', tone: 'done' };
  }
}
