// 意见反馈（#324）：页头「意见反馈」按钮的分类、说明上限，以及 POST /api/general-feedback 请求体的构造。
// 请求体只含后端规定的四个字段（分类、所在步骤、会话号、说明）：后端多一个字段就拒绝；账号名由后端从登录会话取。
// 所在步骤与会话号由调用方从流程状态传入，律师不用填。说明先在这里校验（空、超长），不悄悄截断。
import type { FlowStep } from './types';

export type GeneralFeedbackCategory = 'bug' | 'hard_to_use' | 'suggestion';

export const GENERAL_FEEDBACK_CATEGORIES: { value: GeneralFeedbackCategory; label: string }[] = [
  { value: 'bug', label: '功能异常' },
  { value: 'hard_to_use', label: '使用不便' },
  { value: 'suggestion', label: '改进建议' },
];

/** 与字段反馈的说明上限相同（后端 services/feedback_records.COMMENT_MAX_LENGTH） */
export const GENERAL_FEEDBACK_MAX_LENGTH = 1000;

/** POST /api/general-feedback 的请求体 */
export interface GeneralFeedbackRequest {
  category: GeneralFeedbackCategory;
  step: FlowStep | 'other';
  run_id?: string;
  comment: string;
}

export interface GeneralFeedbackInput {
  category: GeneralFeedbackCategory | null;
  comment: string;
  /** 当前流程步骤；不在流程页（如原告信息表页）时为 'other' */
  step: FlowStep | 'other';
  /** 当前会话号；还没开始分析时没有 */
  runId?: string | null;
}

export type GeneralFeedbackBuild =
  | { ok: true; body: GeneralFeedbackRequest }
  | { ok: false; error: string };

// 会话号固定是 32 位小写十六进制；格式不对的不带（后端会整条拒绝）
const RUN_ID = /^[0-9a-f]{32}$/;

/** 说明去掉首尾空白后的字数（与后端同一口径），弹窗的字数提示也用它 */
export function commentLength(comment: string): number {
  return comment.trim().length;
}

/** 校验并构造请求体；不合格时返回给律师看的中文原因 */
export function buildGeneralFeedback(input: GeneralFeedbackInput): GeneralFeedbackBuild {
  if (!input.category) return { ok: false, error: '请选择一个分类' };
  const comment = input.comment.trim();
  if (!comment) return { ok: false, error: '请填写说明' };
  if (comment.length > GENERAL_FEEDBACK_MAX_LENGTH) {
    return {
      ok: false,
      error: `说明不能超过 ${GENERAL_FEEDBACK_MAX_LENGTH} 字（当前 ${comment.length} 字），请删减后再提交`,
    };
  }
  const body: GeneralFeedbackRequest = { category: input.category, step: input.step, comment };
  if (input.runId && RUN_ID.test(input.runId)) body.run_id = input.runId;
  return { ok: true, body };
}
