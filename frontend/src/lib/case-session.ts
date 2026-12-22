// 本标签页的案件进度（sessionStorage）：刷新页面后可「继续上次的案件」，关掉标签页即清除。
// 只存编号和律师的字段修改；案件本身在后端（过期自动清除），取回时再查。
// 处理中只有分析请求编号（analyzeKey）：刷新后按编号接回同一次分析，不必重新上传、不重复计费；
// 进入审核页后改存会话编号（runId）。
// 记录带上所属账号（owner）：同一标签页换人登录时，不把上一个人改过的字段留给下一个人。
const KEY = 'complaint-case-session';

export interface SavedCaseSession {
  /** 哪个账号的案件；未开启登录时、以及没有这一项的旧记录为 null */
  owner: string | null;
  runId: string | null;
  analyzeKey: string | null;
  edits: Record<string, string>;
  savedAt: number; // 毫秒时间戳
}

/** 登录状态变化后，页面上的案件归谁：过期、退出时仍是原来的人（本人重新登录还要接着做），换人登录才变 */
export function nextCaseOwner(current: string | null, username: string | null): string | null {
  return username ?? current;
}

export function saveCaseSession(
  owner: string | null,
  runId: string,
  edits: Record<string, string>,
): void {
  write({ owner, runId, analyzeKey: null, edits, savedAt: Date.now() });
}

/** 处理中：记下分析请求编号，刷新后可接回这次分析 */
export function saveAnalyzeSession(owner: string | null, analyzeKey: string): void {
  write({ owner, runId: null, analyzeKey, edits: {}, savedAt: Date.now() });
}

function write(data: SavedCaseSession): void {
  try {
    sessionStorage.setItem(KEY, JSON.stringify(data));
  } catch {
    // 隐私模式 / 存储被禁用：只是不能刷新后恢复，不影响当前流程
  }
}

/**
 * 取当前账号（current，还没登录为 null）的记录。
 * 是别人的就清掉；还没登录时只是不给、不清，否则本人刷新后重新登录就接不回来了。
 * 没写所属账号的旧记录照常返回：取案件时后端会挡住别人。
 */
export function loadCaseSession(current: string | null): SavedCaseSession | null {
  try {
    const raw = sessionStorage.getItem(KEY);
    if (!raw) return null;
    const data = JSON.parse(raw) as Partial<SavedCaseSession>;
    const owner = typeof data.owner === 'string' ? data.owner : null;
    if (owner && owner !== current) {
      if (current) clearCaseSession();
      return null;
    }
    const runId = typeof data.runId === 'string' ? data.runId : null;
    const analyzeKey = typeof data.analyzeKey === 'string' ? data.analyzeKey : null;
    if ((!runId && !analyzeKey) || typeof data.savedAt !== 'number') return null;
    const edits: Record<string, string> = {};
    for (const [k, v] of Object.entries(data.edits ?? {})) {
      if (typeof v === 'string') edits[k] = v;
    }
    return { owner, runId, analyzeKey, edits, savedAt: data.savedAt };
  } catch {
    return null;
  }
}

export function clearCaseSession(): void {
  try {
    sessionStorage.removeItem(KEY);
  } catch {
    // 同上，忽略
  }
}
