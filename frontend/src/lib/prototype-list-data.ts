// 【原型，勿合并】清单数据与「点字段名跳到左侧那一行」；与字段表同一套状态，律师改好一项，清单里就少一项
import { buildReviewFields, withValidations } from '@/lib/build-review-fields';
import type { CaseState, ExtractedFields, ValidationCheck } from '@/lib/types';
import { attentionGroups } from '@/lib/prototype-attention-groups';

export function prototypeGroups(
  current: CaseState,
  fields: ExtractedFields,
  edits: Record<string, string>,
  validations: ValidationCheck[],
) {
  const rows = buildReviewFields(current.extracted_fields, current.validations).map((r) =>
    r.key in edits ? { ...r, editedValue: edits[r.key] } : r,
  );
  return attentionGroups(withValidations(rows, fields, validations), validations);
}

export function scrollToSelected() {
  requestAnimationFrame(() =>
    document.querySelector('tr[aria-selected="true"]')?.scrollIntoView({ block: 'nearest' }),
  );
}
