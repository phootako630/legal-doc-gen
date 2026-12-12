// 工作台顶栏的案件标题：「原告 与 被告」与合同编号，取自抽取结果（律师在审核页改过的值不回写这里）
import type { ExtractedFields } from './types';

export interface CaseTitle {
  /** 「原告 与 被告」（起诉、仲裁通用的中性写法）；任一方缺失时为 null，顶栏只显示页标题 */
  parties: string | null;
  contractNo: string | null;
}

function text(v: string | number | null | undefined): string | null {
  if (v === null || v === undefined) return null;
  const s = String(v).trim();
  return s ? s : null;
}

export function caseTitle(fields: ExtractedFields): CaseTitle {
  const plaintiff = text(fields.plaintiff_name_final?.value);
  const defendant = text(fields.defendant_name?.value);
  return {
    parties: plaintiff && defendant ? `${plaintiff} 与 ${defendant}` : null,
    contractNo: text(fields.contract_no?.value),
  };
}
