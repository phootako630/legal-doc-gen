// 「本案是哪份合同」（#635）：律师在页面上的选择、提交前缺什么、写成文字；审核页改选（#640）时带出原来的选择、看有没有变。
// 同一份材料只能标一种（主合同或订单），所以主合同不会同时又是订单；后端另有一道校验（services/contract_choice.py）
import type { ContractAnswer, ContractOption } from './types';

/** 断点问的 key，不是审核页的一栏 */
export const CONTRACT_CHOICE_KEY = 'case_contract';

export type ContractCase = ContractAnswer['choice'];

export const CONTRACT_CASES: { choice: ContractCase; label: string }[] = [
  { choice: 'single', label: '只诉其中一份合同' },
  { choice: 'main_orders', label: '一份主合同加几张订单' },
  { choice: 'merge', label: '几份合同合并起诉' },
  { choice: 'unsure', label: '不确定' },
];

/** 某份合同在本案里是什么：本案合同（或主合同）、订单 */
export type ContractRole = 'contract' | 'order';

/** 还没提交的选择。选哪种情形与每份合同标什么分开记：改选情形不丢已标的 */
export interface ContractDraft {
  choice: ContractCase | null;
  roles: Record<string, ContractRole>;
}

export const EMPTY_DRAFT: ContractDraft = { choice: null, roles: {} };

/** 给一份合同标上或取消：本案合同（主合同）只能有一份，标了新的，原来那份取消 */
export function toggleRole(draft: ContractDraft, filename: string, role: ContractRole): ContractDraft {
  const others = Object.entries(draft.roles).filter(
    ([name, r]) => name !== filename && !(role === 'contract' && r === 'contract'),
  );
  const roles = Object.fromEntries(others);
  if (draft.roles[filename] !== role) roles[filename] = role;
  return { ...draft, roles };
}

/** 可以提交的选择，或还缺什么 */
export function toAnswer(
  { choice, roles }: ContractDraft,
  contracts: ContractOption[],
): { answer: ContractAnswer } | { error: string } {
  if (choice === null) return { error: '请先选择本案的情形' };
  if (choice === 'merge' || choice === 'unsure') return { answer: { choice } };
  const named = (role: ContractRole) =>
    contracts.map((c) => c.filename).filter((name) => roles[name] === role);
  const [contract] = named('contract');
  if (choice === 'single') {
    return contract ? { answer: { choice, contract } } : { error: '请选择本案诉的是哪一份合同' };
  }
  const orders = named('order');
  if (!contract) return { error: '请选择哪一份是主合同' };
  if (orders.length === 0) {
    return { error: '请至少选择一份订单；没有订单的，请选「只诉其中一份合同」' };
  }
  return { answer: { choice, contract, orders } };
}

/** 改选时带出原来的选择 */
export function toDraft({ choice, contract, orders = [] }: ContractAnswer): ContractDraft {
  const roles = Object.fromEntries(orders.map((name): [string, ContractRole] => [name, 'order']));
  return { choice, roles: contract ? { ...roles, [contract]: 'contract' } : roles };
}

/** 是不是同一种选择；订单的先后不算。后端另有一道（contract_choice.normalized） */
export function sameAnswer(a: ContractAnswer, b: ContractAnswer): boolean {
  const key = ({ choice, contract, orders = [] }: ContractAnswer) =>
    JSON.stringify([choice, contract ?? null, [...orders].sort()]);
  return key(a) === key(b);
}

/** 改选时可以提交的选择；还缺什么、或和原来相同不用重新分析的，写明原因 */
export function toNewAnswer(
  draft: ContractDraft,
  contracts: ContractOption[],
  current: ContractAnswer,
): { answer: ContractAnswer } | { error: string } | { same: string } {
  const result = toAnswer(draft, contracts);
  if ('error' in result || !sameAnswer(result.answer, current)) return result;
  return { same: '和原来的选择相同，没有重新分析。' };
}

/** 写成文字，与后端 contract_choice.answer_text 一致：重新问、没生效时告诉律师当时选的是什么 */
export function answerText({ choice, contract, orders }: ContractAnswer): string {
  const label = CONTRACT_CASES.find((c) => c.choice === choice)?.label ?? '';
  if (choice === 'single') return `${label}（《${contract}》）`;
  if (choice === 'main_orders') {
    return `${label}（主合同《${contract}》，订单${(orders ?? []).map((o) => `《${o}》`).join('、')}）`;
  }
  return label;
}
