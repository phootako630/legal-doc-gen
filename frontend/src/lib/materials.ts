// 上传材料的类型选项与齐全判断（上传页律师改了文件类型后在前端重算，与后端 /api/upload 口径一致）
import { canSplit, splitHint } from './material-split';
import type { DocType, ParsedFile } from './types';

export interface DocTypeOption {
  value: DocType;
  label: string;
  hint: string;
}

/** 系统不读取内容的一类：签证单、报价单、结算书（#609） */
export const UNREAD_TYPE: DocType = '签证报价结算资料';

/** 下拉框选项：顺序即显示顺序 */
export const DOC_TYPE_OPTIONS: DocTypeOption[] = [
  { value: '审批表', label: '审批表', hint: '诉讼审批表 / 诉讼流程表' },
  { value: '合同', label: '合同', hint: '本案的安装合同或买卖合同' },
  { value: '补充协议', label: '补充协议', hint: '补充协议、修改单、变更协议' },
  { value: '验收报告', label: '验收报告', hint: '监督检验报告、验收报告' },
  {
    value: '战略合同',
    label: '战略 / 框架合同',
    hint: '主合同引用的战略合同、框架协议',
  },
  {
    value: UNREAD_TYPE,
    label: '签证 / 报价 / 结算资料',
    hint: '签证单、报价单、结算书；系统不读取',
  },
  { value: '未知', label: '其他 / 不确定', hint: '系统不会按特定材料处理' },
];

export function docTypeLabel(type: DocType): string {
  return DOC_TYPE_OPTIONS.find((o) => o.value === type)?.label ?? type;
}

type TypeOf = Pick<ParsedFile, 'identified_type' | 'detected_type'>;

/** 律师改过类型。没记下系统识别结果的，看不出改没改，按没改算 */
export function typeChanged(m: TypeOf): boolean {
  return m.detected_type != null && m.detected_type !== m.identified_type;
}

/** 系统归「其他 / 不确定」、律师没改过 */
const leftUnknown = (m: TypeOf) => m.identified_type === '未知' && !typeChanged(m);

type ListedAs = TypeOf & Pick<ParsedFile, 'is_handover_list'>;

/** 系统没认出类型、要律师选。律师自己改成「其他 / 不确定」的、标题写明是移交清单的不算 */
export function typeUnrecognized(m: ListedAs): boolean {
  return leftUnknown(m) && !m.is_handover_list;
}

/**
 * 标题写明是移交清单、律师没改过类型时写在这份材料下面的话，其余返回 null（#629）。归「其他 / 不确定」是对的：
 * 叫律师选类型，会选成「验收报告」或「合同」，台数、合同份数跟着错
 */
export function handoverListNote(m: ListedAs): string | null {
  return leftUnknown(m) && m.is_handover_list ? '看着像移交清单，类型不用改' : null;
}

/**
 * 没认出类型时写在这份材料下面的话；不用提醒时返回 null。起诉状、仲裁申请书建议移除，不叫律师选类型：
 * 照着选会选成「合同」。移除的是整个文件：系统看出合并了别的材料的先叫拆分，拆出来的一份不建议移除；多页 PDF
 * 看不出有没有合并别的材料（扫描的合同认不出分界），要提醒律师先看里面还有没有
 */
export function unrecognizedNote(m: ParsedFile): string | null {
  if (!typeUnrecognized(m)) return null;
  if (!m.pleading || splitHint(m)) return '未能识别材料类型，请选择';
  const what = `看着像${m.pleading}，不是案件材料`;
  if (m.origin) return `${what}，类型不用改`;
  const remove = `${what}，建议移除`;
  return canSplit(m) ? `${remove}；里面如果还有合同等其他材料，请先拆分` : remove;
}

/** 必须有的材料：缺了不能直接开始分析（验收报告缺失只提醒） */
const REQUIRED: DocType[] = ['审批表', '合同'];
const EXPECTED: DocType[] = ['审批表', '合同', '验收报告'];

export type MaterialRequirement = '必需' | '建议' | '如有';

/** 上传页右侧材料清单的标注：审批表、合同缺了不能直接分析；验收报告缺了只提醒；其余有就传 */
export function materialRequirement(type: DocType): MaterialRequirement {
  if (REQUIRED.includes(type)) return '必需';
  return EXPECTED.includes(type) ? '建议' : '如有';
}

export interface MaterialStatus {
  missing: DocType[]; // 缺少的材料类型（含验收报告）
  canProceed: boolean; // 审批表与合同都有
  unknownCount: number; // 类型为「其他 / 不确定」的文件数
}

export function materialStatus(files: ParsedFile[]): MaterialStatus {
  const present = new Set(files.map((f) => f.identified_type));
  return {
    missing: EXPECTED.filter((t) => !present.has(t)),
    canProceed: files.length > 0 && REQUIRED.every((t) => present.has(t)),
    unknownCount: files.filter((f) => f.identified_type === '未知').length,
  };
}

/** 类型为 type 的材料有几份；files 是已识别的材料，拆出来的各算一份 */
export function materialCount(files: ParsedFile[], type: DocType): number {
  return files.filter((f) => f.identified_type === type).length;
}

/**
 * 「合同」有 2 份及以上时请律师核对类型，返回份数，否则返回 0：战略合同、起诉状认成合同时看不出异常，
 * 会让系统认不准哪份是本案合同。买卖合同和安装合同各一份是正常情况，所以只提醒核对，不说有错
 */
export function contractsToCheck(files: ParsedFile[]): number {
  const count = materialCount(files, '合同');
  return count >= 2 ? count : 0;
}

/** 刚上传完：记下系统识别的类型，之后律师改了也能看出改过 */
export function withDetectedTypes(files: ParsedFile[]): ParsedFile[] {
  return files.map((f) => ({
    ...f,
    detected_type: f.detected_type ?? f.identified_type,
  }));
}
