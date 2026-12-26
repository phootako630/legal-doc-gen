// 定稿（#452）：什么状态显示什么入口和文字、上传前的说明与文件检查、可能传错案件时先问律师；案件到期后补传（#453）
import { RequestError } from './request';
import { beijingToday, shortTime } from './short-time';
import type { FinalDraft, PendingDraftList } from './types';

const WHO_CAN_SEE = '其他律师和管理员都看不到；系统维护者核对系统是否写错时会看到。';

/** 上传前给律师看的说明。180 天 = 后端 SNAPSHOT_RETENTION_DAYS，7 天 = CASE_RETENTION_DAYS；用途与谁能看见 docs/adr/0003-keep-final-drafts.md */
export const FINAL_DRAFT_NOTICE: string[] = [
  '定稿是您下载后修改、实际使用的那份 Word 文件，只用于检查系统写得对不对、改进系统。不交也不影响下载和其他操作。',
  '每次生成起诉状时，系统都会把当时生成的全文存在服务器上，不交定稿也会存。定稿和系统全文从最后一次生成起诉状算起保存 180 天后自动删除。',
  '案件还在「我的案件」里时（从发起起 7 天），您可以重新上传，也可以撤回；撤回会立即删除服务器上的定稿，不会删除系统生成的全文。',
  '案件到期后，还没交的可以在「待补传定稿」里补传；已经交上的，页面上不能再更换或撤回。',
  WHO_CAN_SEE,
];

/** 案件到期后补传之前的说明：交上后页面上就没有入口了，与到期前不同 */
export const LATE_DRAFT_NOTICE: string[] = [
  '定稿是您下载后修改、实际使用的那份 Word 文件，只用于检查系统写得对不对、改进系统。',
  '案件已到期：上传或标记「未修改」后，会从「待补传定稿」里消失，页面上不能再更换或撤回，请先核对好。',
  '定稿和系统生成的全文从最后一次生成起诉状算起保存 180 天后自动删除，现在补传不延长。',
  WHO_CAN_SEE,
];

export interface FinalDraftView {
  /** 现在是什么状态 */
  status: string;
  tone: 'muted' | 'done' | 'warn';
  /** 打开定稿窗口的按钮 */
  entry: string;
  /** 「我的案件」状态一栏的提示；还没交的不催 */
  listHint: string | null;
  /** 上传按钮；不能再传的为 null */
  upload: string | null;
  canMarkUnmodified: boolean;
  /** 撤回按钮；没有可撤回的为 null */
  withdraw: string | null;
}

/** 为空是功能没开、或这个案件不能交：不显示任何入口 */
export function finalDraftView(
  draft: FinalDraft | null | undefined,
  today: string = beijingToday(),
): FinalDraftView | null {
  if (!draft) return null;
  const time = draft.at === null ? '' : `（${shortTime(draft.at, today)}）`;
  switch (draft.status) {
    case 'none':
      return {
        status: '还没有交定稿',
        tone: 'muted',
        entry: '交定稿',
        listHint: null,
        upload: '上传定稿',
        canMarkUnmodified: true,
        withdraw: null,
      };
    case 'unmodified':
      return {
        status: `已标记「未修改，直接使用」${time}`,
        tone: 'done',
        entry: '管理定稿',
        listHint: '定稿：未修改',
        upload: '上传定稿',
        canMarkUnmodified: false,
        withdraw: '撤回标记',
      };
    case 'uploaded':
      return {
        status: `已收到定稿${time}`,
        tone: 'done',
        entry: '管理定稿',
        listHint: '已收到定稿',
        upload: '重新上传',
        canMarkUnmodified: false,
        withdraw: '撤回定稿',
      };
    case 'outdated':
      return {
        status: `交定稿${time}之后又重新生成过起诉状，请按最新的重新交一次`,
        tone: 'warn',
        entry: '重新交定稿',
        listHint: '交定稿后又重新生成过，请重新交',
        upload: '重新上传',
        canMarkUnmodified: true,
        withdraw: '撤回',
      };
  }
}

/** 案件到期后补传：没交时与到期前一样；交上就不能再更换、撤回，只显示收到了 */
export function lateDraftView(draft: FinalDraft, today?: string): FinalDraftView | null {
  const view = finalDraftView(draft, today);
  if (!view || draft.status === 'none') return view;
  return { ...view, upload: null, canMarkUnmodified: false, withdraw: null };
}

/** 补传时后端说已经交过（另一个标签页交的，或上次其实存上了）：返回给律师看的说明；其他错误为 null */
export function alreadySubmitted(err: unknown): string | null {
  return refusal(err, 'already_submitted');
}

/** 已经交过的补传窗口：只写明原因，不再写「还没有交定稿」，也不能再交 */
export function submittedElsewhereView(reason: string): FinalDraftView {
  return {
    status: reason,
    tone: 'warn',
    entry: '',
    listHint: null,
    upload: null,
    canMarkUnmodified: false,
    withdraw: null,
  };
}

/** 读取待补传的案件。后端说没有这个接口（功能没开，或升级途中还是旧版）就当作没有；其他错误照常抛出 */
export async function pendingOrNone(
  load: () => Promise<PendingDraftList>,
): Promise<PendingDraftList> {
  try {
    return await load();
  } catch (err) {
    if (err instanceof RequestError && err.status === 404) return { cases: [], complete: true };
    throw err;
  }
}

/**
 * 刚交上、去掉的案件先从列表里移除，不等重新读取：读取慢或失败时，留着的那一行再打开会写「还没有交定稿」，
 * 律师再点「未修改」就会删掉刚交的文件
 */
export function withoutCase(data: PendingDraftList | null, runId: string): PendingDraftList | null {
  return data && { ...data, cases: data.cases.filter((c) => c.run_id !== runId) };
}

/**
 * 要不要显示「待补传定稿」一栏。没有要补传的不显示；没列全、或一次都没取到时要显示并说明，免得律师以为没有。
 * offline：「我的案件」列表也没读到，多半是断网，那边已经说明，这里不重复
 */
export function showsPending(
  data: PendingDraftList | null,
  error: string | null,
  offline: boolean,
): boolean {
  if (data) return data.cases.length > 0 || !data.complete;
  return error !== null && !offline;
}

const MAX_MB = 20; // 与后端 services/docx_check.py 的 MAX_MB 一致

/** 选好文件先在本地查一遍，不用等传完；返回中文原因，没问题为 null。文件是否损坏由后端判断 */
export function finalDraftFileError(file: Pick<File, 'name' | 'size'>): string | null {
  const name = file.name.toLowerCase();
  if (/\.(doc|wps)$/.test(name)) {
    return `《${file.name}》不是 .docx 格式：请用 Word 或 WPS 打开后「另存为」.docx 再上传`;
  }
  if (!name.endsWith('.docx')) return `《${file.name}》格式不支持：定稿只收 Word（.docx）文件`;
  if (file.size === 0) return `《${file.name}》是空文件，请检查后重新选择`;
  if (file.size > MAX_MB * 1024 * 1024) {
    return `《${file.name}》超过 ${MAX_MB} MB 的上限：请用 Word 或 WPS 打开，删去或压缩图片后再上传`;
  }
  return null;
}

/** 后端因为 reason 没有保存：返回给律师看的说明；其他错误为 null */
function refusal(err: unknown, reason: 'needs_confirmation' | 'already_submitted'): string | null {
  if (!(err instanceof RequestError)) return null;
  const body = err.body as { reason?: unknown } | null;
  return body?.reason === reason ? err.message : null;
}

/** 上传；后端认不出是本案的，先问律师，确认了再传一次。律师说不是本案的返回 null，其他错误照常抛出 */
export async function uploadConfirmed(
  send: (confirmed: boolean) => Promise<FinalDraft>,
  ask: (reason: string) => Promise<boolean>,
): Promise<FinalDraft | null> {
  try {
    return await send(false);
  } catch (err) {
    const doubt = refusal(err, 'needs_confirmation'); // 认不出是本案的文件
    if (doubt === null) throw err;
    return (await ask(doubt)) ? send(true) : null;
  }
}
