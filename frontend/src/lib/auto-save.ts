// 自动保存律师的修改（#359）：连续修改合并提交、没存上自动重试、登录过期时留着等本人回来、别处改过时停下。
// 只管状态转换和何时发送，不碰界面和网络：发送由调用方给的 send 完成，每次提交全部修改和所见版本号。

export type Edits = Record<string, string>;

/** saved 已保存；saving 有修改正在存或马上要存；retrying 没存上，稍后自动再试；login 登录过期，等本人重新登录；
 * conflict 别处改过；expired 案件已到期或不存在。后两种不再保存 */
export type SavePhase = 'saved' | 'saving' | 'retrying' | 'login' | 'conflict' | 'expired';

export interface SaveState {
  phase: SavePhase;
  /** 服务器上的版本号与修改 */
  version: number;
  saved: Edits;
  /** 页面上的全部修改 */
  local: Edits;
  /** 正在提交的内容 */
  sending: Edits | null;
  /** 提交过但没收到结果的内容：请求可能已经执行、只是响应丢了，下次提交会得到冲突，要认出是自己存的 */
  unconfirmed: Edits[];
  /** 连续失败次数 */
  failures: number;
}

/** 冲突时服务器上的最新内容 */
export interface LatestEdits {
  version: number;
  edits: Edits;
}

export type SaveResult<L extends LatestEdits = LatestEdits> =
  | { type: 'saved'; version: number }
  | { type: 'conflict'; latest: L }
  | { type: 'expired' }
  | { type: 'login' }
  | { type: 'failed' };

/** 停下输入这么久才提交（毫秒） */
const SAVE_DELAY = 500;
const RETRY_DELAYS = [2_000, 5_000, 10_000, 20_000, 30_000];

/** 第 failures 次失败后等多久再试（毫秒）：逐次加长，最长 30 秒 */
export function retryDelay(failures: number): number {
  return RETRY_DELAYS[Math.min(failures, RETRY_DELAYS.length) - 1];
}

function sameEdits(a: Edits, b: Edits): boolean {
  const keys = Object.keys(a);
  return keys.length === Object.keys(b).length && keys.every((k) => k in b && a[k] === b[k]);
}

/** 页面上有还没存到服务器的修改 */
export function isDirty(s: SaveState): boolean {
  return !sameEdits(s.local, s.saved);
}

/** 离开会丢修改：到期的案件怎么也存不上，不再拦 */
export function losesEdits(s: SaveState): boolean {
  return isDirty(s) && s.phase !== 'expired' && s.phase !== 'conflict';
}

/** local 不传表示和服务器一致；传了是要补存的修改（升级前存在浏览器里的） */
export function openState(version: number, saved: Edits, local: Edits = saved): SaveState {
  const phase = sameEdits(saved, local) ? 'saved' : 'saving';
  return { phase, version, saved, local, sending: null, unconfirmed: [], failures: 0 };
}

export function edited(s: SaveState, local: Edits): SaveState {
  const next = { ...s, local };
  if (s.phase === 'saved' || s.phase === 'saving') {
    next.phase = isDirty(next) || s.sending ? 'saving' : 'saved';
  }
  return next;
}

export function sendStarted(s: SaveState): SaveState {
  return { ...s, sending: s.local };
}

export function sendSettled(s: SaveState, result: SaveResult): SaveState {
  const idle = { ...s, sending: null };
  if (result.type === 'saved') return confirmed(idle, result.version, s.sending ?? s.saved);
  if (result.type === 'expired') return { ...idle, phase: 'expired' };
  if (result.type === 'login') return { ...idle, phase: 'login' };
  if (result.type === 'failed') {
    const unconfirmed = s.sending ? [...s.unconfirmed, s.sending] : s.unconfirmed;
    return { ...idle, phase: 'retrying', failures: s.failures + 1, unconfirmed };
  }
  const { version, edits } = result.latest;
  const mine = version === s.version + 1 && s.unconfirmed.some((e) => sameEdits(e, edits));
  return mine ? confirmed(idle, version, edits) : { ...idle, phase: 'conflict' };
}

function confirmed(s: SaveState, version: number, saved: Edits): SaveState {
  const next = { ...s, version, saved, unconfirmed: [], failures: 0 };
  return { ...next, phase: isDirty(next) ? 'saving' : 'saved' };
}

/** 别处改过时，页面上哪些修改没存上：和最新内容不同的才算，返回字段 key → 律师填的值 */
export function lostEdits(s: SaveState, latest: Edits): Edits {
  return Object.fromEntries(
    Object.entries(s.local).filter(([k, v]) => v !== s.saved[k] && v !== latest[k]),
  );
}

interface AutoSaveOptions<L extends LatestEdits> {
  initial: SaveState;
  send: (version: number, edits: Edits) => Promise<SaveResult<L>>;
  onChange: (state: SaveState) => void;
  /** 别处改过：latest 是服务器上的最新内容，lost 是没存上的修改 */
  onConflict: (latest: L, lost: Edits) => void;
  /** 判定冲突前，让页面把正在输入、还没确认的内容交出来（会同步调用 update） */
  collectDraft: () => void;
}

export interface AutoSave {
  state: () => SaveState;
  update: (edits: Edits) => void;
  /** 立即存完；返回是否全部存上。生成、切换案件、退出登录前调用 */
  flush: () => Promise<boolean>;
  /** 本人重新登录后接着存 */
  resume: () => void;
  /** 离开案件或换人：之后不再发送，也不再回报 */
  stop: () => void;
}

export function createAutoSave<L extends LatestEdits>(options: AutoSaveOptions<L>): AutoSave {
  let state = options.initial;
  let timer: ReturnType<typeof setTimeout> | undefined;
  let running: Promise<void> | null = null;
  let stopped = false;

  const set = (next: SaveState) => {
    state = next;
    options.onChange(next);
  };

  const schedule = (delay: number) => {
    clearTimeout(timer);
    timer = setTimeout(() => void submit(), delay);
  };

  const submit = (): Promise<void> => {
    clearTimeout(timer);
    running ??= submitOnce().finally(() => {
      running = null;
    });
    return running;
  };

  const submitOnce = async () => {
    set(sendStarted(state));
    const result = await options.send(state.version, state.sending ?? state.local);
    if (stopped) return;
    if (result.type === 'conflict') options.collectDraft();
    set(sendSettled(state, result));
    if (state.phase === 'saving') schedule(SAVE_DELAY);
    else if (state.phase === 'retrying') schedule(retryDelay(state.failures));
    else if (state.phase === 'conflict' && result.type === 'conflict') {
      options.onConflict(result.latest, lostEdits(state, result.latest.edits));
    }
  };

  const canSend = () => !stopped && isDirty(state) && !['conflict', 'expired'].includes(state.phase);

  if (canSend()) schedule(0);
  return {
    state: () => state,
    update: (edits) => {
      if (stopped) return;
      set(edited(state, edits));
      // 重试等待中不提前：按原定时间连同新修改一起提交
      if (state.phase === 'saving' && !running) schedule(SAVE_DELAY);
    },
    flush: async () => {
      if (running) await running;
      while (canSend()) {
        await submit();
        if (state.phase !== 'saving' && state.phase !== 'saved') break;
      }
      return !stopped && !isDirty(state);
    },
    resume: () => {
      if (state.phase === 'login' && canSend()) void submit();
    },
    stop: () => {
      stopped = true;
      clearTimeout(timer);
    },
  };
}
