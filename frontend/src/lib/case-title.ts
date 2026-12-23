// 工作台顶栏的案件标题：「原告 与 被告」与合同编号；律师在审核页改过的值优先（口径同 applyEditMap：改过就用改后的值）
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

export function caseTitle(fields: ExtractedFields, edits: Record<string, string> = {}): CaseTitle {
  const pick = (key: 'plaintiff_name_final' | 'defendant_name' | 'contract_no') =>
    text(key in edits ? edits[key] : fields[key]?.value);
  const plaintiff = pick('plaintiff_name_final');
  const defendant = pick('defendant_name');
  return {
    parties: plaintiff && defendant ? `${plaintiff} 与 ${defendant}` : null,
    contractNo: pick('contract_no'),
  };
}
