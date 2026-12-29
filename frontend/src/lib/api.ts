// 后端 API 客户端：封装 /api/upload、/api/extract、/api/generate、/api/validate 等接口的 fetch 调用
import type {
  UploadResponse,
  UploadProgress,
  LlmProgress,
  ExtractResponse,
  GenerateResponse,
  GeneratedComplaint,
  ValidateResponse,
  EditedOriginals,
  ExtractedFields,
  ParsedFile,
  SplitPiece,
  CaseState,
  CaseSummary,
  FeedbackRequest,
} from './types';
import type { SaveResult } from './auto-save';
import { decodeDocx } from './complaint-docx';
import { noteServerError } from './error-report';
import type { GeneralFeedbackRequest } from './general-feedback';
import { apiFetch, noteLoginRequired } from './page-account';

const BASE = '/api';

/** fetch 包装：将网络层异常（TypeError: Failed to fetch）转为中文错误；登录失效时通知回登录页；
 * 后端 5xx 上报（只报接口名与状态码） */
async function safeFetch(url: string, opts?: RequestInit): Promise<Response> {
  let res: Response;
  try {
    res = await apiFetch(url, opts);
  } catch {
    throw new Error('网络连接失败，请检查网络设置后重试');
  }
  noteLoginRequired(res);
  noteServerError(url, res);
  return res;
}

/** 进度轮询用：失败由调用方静默处理，但后端 5xx 仍上报（只报接口名与状态码） */
async function pollFetch(url: string): Promise<Response> {
  const res = await apiFetch(url);
  noteServerError(url, res);
  return res;
}

/** 从后端响应中提取中文错误信息 */
async function extractError(res: Response, fallback: string): Promise<Error> {
  try {
    const body = await res.json();
    const detail = body?.detail;
    if (typeof detail === 'string') return new Error(detail);
  } catch {
    // 忽略 JSON 解析失败
  }
  return new Error(`${fallback}（HTTP ${res.status}）`);
}

/** 提交被拒绝：案件在别处改过或断点已回答过；latest 是最新的案件 */
export class CaseChangedError extends Error {
  constructor(
    message: string,
    readonly latest: CaseState,
  ) {
    super(message);
  }
}

/** 案件不存在或已到期清除：重试没有用 */
export class CaseGoneError extends Error {}

/** 案件类接口的出错响应 → 对应的错误 */
async function caseError(res: Response, fallback: string): Promise<Error> {
  if (res.status === 409) {
    const body = (await res.json()) as { detail: string; case: CaseState };
    return new CaseChangedError(body.detail, body.case);
  }
  const err = await extractError(res, fallback);
  return res.status === 404 || res.status === 410 ? new CaseGoneError(err.message) : err;
}

/** 上传文件，返回解析结果。takenNames：补传时已有材料的文件名，后端给同名的新材料编号 */
export async function uploadFiles(
  files: File[],
  progressId: string,
  takenNames: string[] = [],
): Promise<UploadResponse> {
  const form = new FormData();
  files.forEach((f) => form.append('files', f));
  // 进度 id：后端按它隔离进度，多人同时上传时进度条互不串
  form.append('progress_id', progressId);
  takenNames.forEach((n) => form.append('taken_names', n));
  const res = await safeFetch(`${BASE}/upload`, { method: 'POST', body: form });
  // 超过服务器上限时 nginx 直接返回 413（英文 HTML 页，没有 detail）：给中文提示
  if (res.status === 413) {
    throw new Error('上传的文件总大小超过服务器上限，请删除不需要的文件或压缩扫描件后重试');
  }
  if (!res.ok) throw await extractError(res, '上传失败');
  return res.json() as Promise<UploadResponse>;
}

/**
 * 按律师确认的划分拆分合并文件，返回拆出的各份材料。服务器暂存过的凭 file_id 取回；
 * 没有暂存的（暂存开关关闭时的文字版 PDF）把浏览器里的文件再传一次。
 */
export async function splitMaterial(
  material: ParsedFile,
  file: File,
  pieces: SplitPiece[],
  takenNames: string[],
): Promise<ParsedFile[]> {
  const form = new FormData();
  form.append(
    'request',
    JSON.stringify({
      filename: material.filename,
      pieces,
      file_id: material.file_id ?? null,
      taken_names: takenNames,
    }),
  );
  if (!material.file_id) form.append('file', file);
  const res = await safeFetch(`${BASE}/upload/split`, { method: 'POST', body: form });
  if (!res.ok) throw await extractError(res, '拆分失败');
  return ((await res.json()) as { files: ParsedFile[] }).files;
}

/** 查询某次上传的处理进度（上传期间轮询用；失败静默返回 null，不打断上传流程） */
export async function fetchUploadProgress(progressId: string): Promise<UploadProgress | null> {
  try {
    const res = await pollFetch(`${BASE}/upload/progress?progress_id=${encodeURIComponent(progressId)}`);
    if (!res.ok) return null;
    return (await res.json()) as UploadProgress;
  } catch {
    return null;
  }
}

/** 查询抽取任务的 LLM 处理阶段（抽取期间轮询用；失败静默返回 null，不打断流程） */
export async function fetchExtractProgress(): Promise<LlmProgress | null> {
  try {
    const res = await pollFetch(`${BASE}/extract/progress`);
    if (!res.ok) return null;
    return (await res.json()) as LlmProgress;
  } catch {
    return null;
  }
}

/** 调用 LLM 完成抽取与校验；携带文件名/类型/是否扫描件，供后端结构化拼装与 OCR 标记 */
export async function extractFields(
  files: ParsedFile[],
  internetAllowed: boolean,
): Promise<ExtractResponse> {
  const res = await safeFetch(`${BASE}/extract`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      files: files.map((f) => ({
        filename: f.filename,
        text: f.text,
        is_scanned: f.is_scanned,
        identified_type: f.identified_type,
        pages: f.pages ?? [],
        scan_layer_pages: f.scan_layer_pages ?? [],
        file_id: f.file_id ?? null,
      })),
      internet_allowed: internetAllowed,
    }),
  });
  if (!res.ok) throw await extractError(res, '字段抽取失败');
  return res.json() as Promise<ExtractResponse>;
}

/**
 * 查询某次分析的处理阶段（分析期间轮询用；失败静默返回 null，不打断流程）。
 * requestKey 即该次分析的请求编号（Idempotency-Key），后端按它隔离进度。
 */
export async function fetchAnalyzeProgress(requestKey: string): Promise<LlmProgress | null> {
  try {
    const res = await pollFetch(`${BASE}/analyze/progress?progress_id=${encodeURIComponent(requestKey)}`);
    if (!res.ok) return null;
    return (await res.json()) as LlmProgress;
  } catch {
    return null;
  }
}

/** 登录已失效，请求没有执行：本人重新登录后可以原样再来 */
export class LoginRequiredError extends Error {}

/** 请求编号不能再用（编号对应的案件接不下去、或对应别的材料）：再试要换一个新的 */
export class RequestKeySpentError extends Error {}

/**
 * 发起分析（清点→抽取→代码校验），后端受理后立即返回案件编号，不等结果。
 * requestKey：同一批材料的请求编号。没送到、响应丢了时用同一个再试，后端不会重复分析。
 */
export async function startAnalysis(
  files: ParsedFile[],
  requestKey: string,
): Promise<string> {
  const res = await safeFetch(`${BASE}/analyze/start`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'Idempotency-Key': requestKey },
    body: JSON.stringify({
      files: files.map((f) => ({
        filename: f.filename,
        text: f.text,
        is_scanned: f.is_scanned,
        identified_type: f.identified_type,
        detected_type: f.detected_type ?? null,
        // 总页数：缺了后端记成 0，材料面板按页数核对的跳页（原文未找到跳到出处写的页等）一律跳不了
        page_count: f.page_count,
        pages: f.pages ?? [],
        scan_layer_pages: f.scan_layer_pages ?? [],
        file_id: f.file_id ?? null,
        source_id: f.source_id ?? null,
        origin: f.origin ?? null,
      })),
      // 系统没有联网查询：固定为 false，模型才不会在说明里写「需联网补全」
      internet_allowed: false,
    }),
  });
  if (res.ok) return ((await res.json()) as { run_id: string }).run_id;
  const err = await extractError(res, '没能开始分析');
  if (res.status === 401) throw new LoginRequiredError(err.message);
  if (res.status === 409 || res.status === 422) throw new RequestKeySpentError(err.message);
  throw err;
}

/**
 * 分析失败的案件从中断处接着分析。已受理、或已经在分析（连点、在别处点过）返回 null；
 * 别处已经分析完的返回最新的案件；不能重新分析时抛中文原因。
 */
export async function reanalyzeCase(runId: string): Promise<CaseState | null> {
  const url = `${BASE}/case/${encodeURIComponent(runId)}/reanalyze`;
  const res = await safeFetch(url, { method: 'POST' });
  if (res.ok) return null;
  const err = await caseError(res, '没能重新分析');
  if (!(err instanceof CaseChangedError)) throw err;
  return err.latest.status === 'analyzing' ? null : err.latest;
}

/**
 * 升级前发起的分析，只记着请求编号：刷新后接回同一次分析。后端还在跑就等它跑完（可能几分钟），
 * 已跑完直接返回；找不到（失败 / 服务重启 / 过期）时抛中文错误。
 */
export async function fetchAnalyzeResult(requestKey: string, signal?: AbortSignal): Promise<CaseState> {
  const res = await safeFetch(`${BASE}/analyze/result?key=${encodeURIComponent(requestKey)}`, { signal });
  if (!res.ok) throw await extractError(res, '取回上次的分析失败');
  return res.json() as Promise<CaseState>;
}

/** 本人发起、还没到期的案件，最新的在前 */
export async function fetchCases(signal?: AbortSignal): Promise<CaseSummary[]> {
  const res = await safeFetch(`${BASE}/cases`, { signal });
  if (!res.ok) throw await extractError(res, '读取案件列表失败');
  return res.json() as Promise<CaseSummary[]>;
}

const NOT_RUNNING: LlmProgress = {
  active: false,
  stage: '',
  stage_index: 0,
  total_stages: 0,
  stage_elapsed_s: 0,
};

/**
 * 查询分析中的案件跑到哪一步（进度页、等分析结束时轮询）；active 为 false 表示已经跑完或中断。
 * 失败静默返回 null，下次再查；案件打不开了按跑完处理，由随后取案件时说明原因。
 */
export async function fetchCaseProgress(
  runId: string,
  signal?: AbortSignal,
): Promise<LlmProgress | null> {
  try {
    const url = `${BASE}/case/${encodeURIComponent(runId)}/progress`;
    const res = await safeFetch(url, { signal });
    if (res.status === 404) return NOT_RUNNING;
    return res.ok ? ((await res.json()) as LlmProgress) : null;
  } catch {
    return null;
  }
}

const SAVE_TIMEOUT_MS = 20_000;

/** 保存律师在审核页的全部修改；不抛错，结果交给自动保存（lib/auto-save.ts）处理 */
export async function saveCaseEdits(
  runId: string,
  version: number,
  edits: Record<string, string>,
): Promise<SaveResult<CaseState>> {
  // 断网时请求可能一直挂着：超时算没存上，好让律师看到提示并自动重试
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), SAVE_TIMEOUT_MS);
  try {
    const res = await safeFetch(`${BASE}/case/${encodeURIComponent(runId)}/edits`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ version, edits }),
      signal: ctrl.signal,
    });
    if (res.status === 401) return { type: 'login' };
    if (!res.ok) throw await caseError(res, '保存失败');
    return { type: 'saved', version: ((await res.json()) as { version: number }).version };
  } catch (err) {
    if (err instanceof CaseChangedError) return { type: 'conflict', latest: err.latest };
    return { type: err instanceof CaseGoneError ? 'expired' : 'failed' };
  } finally {
    clearTimeout(timer);
  }
}

/** 在断点处提交律师决定并恢复 agent；可能再次返回 pending，直至 pending=null */
export async function resumeCase(
  runId: string,
  decisions: Record<string, string | number | null>,
  version: number,
): Promise<CaseState> {
  const res = await safeFetch(`${BASE}/resume`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ run_id: runId, decisions, version }),
  });
  if (!res.ok) throw await caseError(res, '恢复失败');
  return res.json() as Promise<CaseState>;
}

/** 取回案件当前状态（刷新页面、从「我的案件」打开）；过期或不存在时抛 CaseGoneError */
export async function fetchCase(runId: string, signal?: AbortSignal): Promise<CaseState> {
  const res = await safeFetch(`${BASE}/case/${encodeURIComponent(runId)}`, { signal });
  if (!res.ok) throw await caseError(res, '打开案件失败');
  return res.json() as Promise<CaseState>;
}

/**
 * 审核工作区里 Word 材料（#247）的解析文字。url 由视图模型给出（只含会话编号与不透明材料引用，不含文件名）。
 * 失败时抛出的错误带 HTTP 状态 status，材料面板按它提示原因（review-workspace.materialLoadErrorMessage）。
 */
export async function fetchMaterialText(url: string, signal?: AbortSignal): Promise<string> {
  const res = await safeFetch(url, { signal });
  if (!res.ok) throw Object.assign(new Error(`HTTP ${res.status}`), { status: res.status });
  const body = (await res.json()) as { text: string };
  return body.text;
}

/**
 * 审核工作区（#246）：律师选中一个字段时报一次「查看字段材料」，只带字段 key，供 #244 统计。
 * 统计用的小请求，失败不打扰律师（不抛错）；登录失效、5xx 照常经 safeFetch 处理。
 */
export async function reportMaterialView(runId: string, field: string): Promise<void> {
  try {
    await safeFetch(`${BASE}/case/${encodeURIComponent(runId)}/material-view`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ field }),
    });
  } catch {
    // 网络失败：少记一次统计，不影响审核
  }
}

/** 按模板生成起诉状（全文和 Word 文件）；version 是律师看到的版本，别处改过时抛 CaseChangedError */
export async function generateComplaint(
  validatedJson: ExtractedFields,
  runId: string,
  version: number,
): Promise<GeneratedComplaint> {
  const res = await safeFetch(`${BASE}/generate`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ validated_json: validatedJson, run_id: runId, version }),
  });
  if (!res.ok) throw await caseError(res, '起诉状生成失败');
  const body = (await res.json()) as GenerateResponse;
  return {
    text: body.complaint_text,
    paragraphs: body.paragraphs,
    docx: decodeDocx(body.docx_base64),
    missingFields: body.missing_fields,
  };
}

/**
 * 审核页律师改字段后重算确定性校验（#216，不调模型）。validatedJson 与生成起诉状时提交的字段同一份；
 * originals 是律师改过的字段原来的样子，后端据此推它们的来源（#541）；runId 让后端连同读材料原文的提醒一起重算。
 * 返回新结论与系统重新推出的字段（#422）。失败抛错，由调用方保留原结论并提示「可能不是最新」。
 */
export async function recheckValidations(
  validatedJson: ExtractedFields,
  originals: EditedOriginals,
  runId: string | undefined,
  signal?: AbortSignal,
): Promise<ValidateResponse> {
  const res = await safeFetch(`${BASE}/validate`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      validated_json: validatedJson,
      run_id: runId,
      edited_originals: originals,
    }),
    signal,
  });
  if (!res.ok) throw await extractError(res, '重新校验失败');
  return res.json() as Promise<ValidateResponse>;
}

/** 提交律师对某个字段（或整体）的问题反馈 */
export async function submitFeedback(req: FeedbackRequest): Promise<void> {
  const res = await safeFetch(`${BASE}/feedback`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(req),
  });
  if (!res.ok) throw await extractError(res, '反馈提交失败');
}

/** 提交意见反馈（页头「意见反馈」按钮，#324）；请求体由 general-feedback.buildGeneralFeedback 构造。失败抛后端的中文原因 */
export async function submitGeneralFeedback(body: GeneralFeedbackRequest): Promise<void> {
  const res = await safeFetch(`${BASE}/general-feedback`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  if (!res.ok) throw await extractError(res, '意见反馈提交失败');
}
