// 本标签页正在做的案件（sessionStorage）：刷新页面后直接回到它，关掉标签页即清除（之后从「我的案件」打开）。
// 只存编号，案件与律师的修改都在后端。处理中只有分析请求编号（analyzeKey）：刷新后按编号接回同一次分析，
// 不必重新上传、不重复计费；有了会话编号（runId）就改存它。
// 记录带上所属账号（owner）：同一标签页换人登录时，不把上一个人的案件留给下一个人。
//
// 「我的案件」上线（#359）前，律师的修改也存在这里（edits）。升级当天开着的标签页刷新后要把它补存到服务器，
// 存上之前记录里一直留着；所有旧标签页都关掉后，edits 就不会再出现。
const KEY = 'complaint-case-session';

export interface SavedCaseSession {
  /** 哪个账号的案件；未开启登录时、以及没有这一项的旧记录为 null */
  owner: string | null;
  runId: string | null;
  analyzeKey: string | null;
  /** 升级前存在浏览器里、还没存到服务器的修改；没有为 null */
  edits: Record<string, string> | null;
}

/** 登录状态变化后，页面上的案件归谁：过期、退出时仍是原来的人（本人重新登录还要接着做），换人登录才变 */
export function nextCaseOwner(current: string | null, username: string | null): string | null {
  return username ?? current;
}

export function saveCaseSession(session: SavedCaseSession): void {
  try {
    sessionStorage.setItem(KEY, JSON.stringify(session));
  } catch {
    // 隐私模式 / 存储被禁用：只是刷新后不能直接回到案件，不影响当前流程
  }
}

/**
 * 取当前账号（current，还没登录为 null）的记录。
 * 是别人的就清掉；还没登录时只是不给、不清，否则本人刷新后重新登录就回不到案件了。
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
    if (!runId && !analyzeKey) return null;
    const edits = Object.entries(data.edits ?? {}).filter(([, v]) => typeof v === 'string');
    return { owner, runId, analyzeKey, edits: edits.length ? Object.fromEntries(edits) : null };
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

/** 旧标签页里的修改要不要补存：服务器上已有修改的不覆盖；只有审核过的案件才有修改 */
export function editsToMigrate(
  session: SavedCaseSession | null,
  loaded: { status: string; edits: Record<string, string>; version: number },
): Record<string, string> | null {
  const editable = loaded.status === 'review' || loaded.status === 'generated';
  if (!session?.edits || !editable || Object.keys(loaded.edits).length > 0) return null;
  return session.edits;
}
