// 选本案是哪份合同（#635）：先选情形，再标出哪份是本案合同（或哪份是主合同、哪些是订单），写明这样选的后果。
// 停下来问的那一页（ContractChoiceStep）与审核页的改选（ContractRechooseStep）共用
import { ChoiceChip } from '@/components/layout/ChoiceChip';
import { Notice } from '@/components/layout/Notice';
import {
  CONTRACT_CASES,
  toggleRole,
  type ContractCase,
  type ContractDraft,
  type ContractRole,
} from '@/lib/contract-choice';
import type { ContractOption } from '@/lib/types';

/** 选了某种情形后，每份合同可以标成什么 */
const ROLES: Record<ContractCase, { role: ContractRole; label: string }[]> = {
  single: [{ role: 'contract', label: '本案合同' }],
  main_orders: [
    { role: 'contract', label: '主合同' },
    { role: 'order', label: '订单' },
  ],
  merge: [],
  unsure: [],
};

const LEFT_BLANK =
  '扫描合同的内容不会采用，付款、违约、争议条款和签约日期等留【待补充】，由您填写。';

/** 这样选的后果 */
const RESULT: Record<ContractCase, string> = {
  single: '其余合同的内容不会采用。',
  main_orders:
    '付款、违约、争议、质保条款和签约日期取自主合同。合同总价仍按审批表写；订单的台数、金额会列在审核页，请您核对。没有选为主合同或订单的，内容不会采用。',
  merge: `系统还不支持几份合同合并起诉，需要您手工合并。提交后，${LEFT_BLANK}`,
  unsure: `提交后，${LEFT_BLANK}`,
};

/** 主合同认成了别的类型（如战略合同），不在列表里 */
const MAIN_NOT_LISTED = '主合同没列出来的，可在「补充材料」里把它的类型改为「合同」。';

function ContractList({ contracts, draft, disabled, onToggle }: {
  contracts: ContractOption[];
  draft: ContractDraft;
  disabled: boolean;
  onToggle: (filename: string, role: ContractRole) => void;
}) {
  const roles = draft.choice ? ROLES[draft.choice] : [];
  return (
    <ul className="divide-y rounded-lg border">
      {contracts.map(({ filename, is_scanned, page_count }) => (
        <li key={filename} className="flex min-h-13 flex-wrap items-center gap-x-4 gap-y-2 px-3 py-2">
          <div className="min-w-0 flex-1 basis-56">
            <p className="text-sm break-words">{filename}</p>
            <p className="text-xs text-muted-foreground">
              {is_scanned ? '扫描件' : '文字版'}
              {page_count > 0 && `，${page_count} 页`}
            </p>
          </div>
          {roles.length > 0 && (
            <div className="flex gap-2">
              {roles.map(({ role, label }) => (
                <ChoiceChip
                  key={role}
                  aria-label={`《${filename}》是${label}`}
                  selected={draft.roles[filename] === role}
                  disabled={disabled}
                  onClick={() => onToggle(filename, role)}
                >
                  {label}
                </ChoiceChip>
              ))}
            </div>
          )}
        </li>
      ))}
    </ul>
  );
}

interface ContractChoiceFormProps {
  contracts: ContractOption[];
  draft: ContractDraft;
  disabled: boolean;
  onChange: (draft: ContractDraft) => void;
  /** 这一页能去「补充材料」，主合同没列出来时指给律师 */
  canSupplement: boolean;
}

export function ContractChoiceForm({
  contracts,
  draft,
  disabled,
  onChange,
  canSupplement,
}: ContractChoiceFormProps) {
  return (
    <>
      <div role="radiogroup" aria-label="本案的情形" className="flex flex-wrap gap-2">
        {CONTRACT_CASES.map(({ choice, label }) => (
          <ChoiceChip
            key={choice}
            role="radio"
            aria-checked={draft.choice === choice}
            selected={draft.choice === choice}
            disabled={disabled}
            onClick={() => onChange({ ...draft, choice })}
            className="py-2 text-sm"
          >
            {label}
          </ChoiceChip>
        ))}
      </div>

      <ContractList
        contracts={contracts}
        draft={draft}
        disabled={disabled}
        onToggle={(filename, role) => onChange(toggleRole(draft, filename, role))}
      />

      {draft.choice === 'merge' && <Notice role="status">{RESULT.merge}</Notice>}
      {draft.choice && draft.choice !== 'merge' && (
        <p role="status" className="text-sm text-muted-foreground">
          {RESULT[draft.choice]}
          {draft.choice === 'main_orders' && canSupplement && MAIN_NOT_LISTED}
        </p>
      )}
    </>
  );
}
