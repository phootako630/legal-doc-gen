// 拆分弹窗里一段页的标题行：属于第几份材料、页码范围、类型（或归入另一份材料）下拉框、并回上一段
import { Undo2 } from 'lucide-react';
import { NativeSelect } from '@/components/layout/NativeSelect';
import { materialNumber, pageRange, roots, type Section } from '@/lib/material-split';
import { DOC_TYPE_OPTIONS, docTypeLabel } from '@/lib/materials';
import type { DocType } from '@/lib/types';

const JOIN = 'join:';

interface SplitSectionHeaderProps {
  sections: Section[];
  index: number;
  disabled: boolean;
  onType: (index: number, type: DocType) => void;
  onJoin: (index: number, root: number) => void;
  onMerge: (index: number) => void;
}

export function SplitSectionHeader({
  sections,
  index,
  disabled,
  onType,
  onJoin,
  onMerge,
}: SplitSectionHeaderProps) {
  const section = sections[index];
  const number = materialNumber(sections, section);
  const others = roots(sections).filter((r) => r.start !== section.start);
  const change = (value: string) =>
    value.startsWith(JOIN)
      ? onJoin(index, Number(value.slice(JOIN.length)))
      : onType(index, value as DocType);
  return (
    <div className="col-span-full flex flex-wrap items-center gap-x-3 gap-y-1 rounded-md bg-secondary px-3 py-1 text-sm">
      <span className="font-semibold">
        材料 {number}
        {section.joinTo !== null && '（续）'}
      </span>
      <span className="text-xs text-muted-foreground tabular-nums">
        {pageRange(section.start, section.end)}
      </span>
      <NativeSelect
        aria-label={`第 ${section.start} 页起这一段的材料类型`}
        value={section.joinTo === null ? section.type : `${JOIN}${section.joinTo}`}
        disabled={disabled}
        onChange={(e) => change(e.target.value)}
        className="ml-auto h-7 w-56 text-xs"
      >
        <optgroup label="单独一份材料">
          {DOC_TYPE_OPTIONS.map((o) => (
            <option key={o.value} value={o.value} title={o.hint}>
              {o.value === '未知' ? '不确定（拆分后按标题识别）' : o.label}
            </option>
          ))}
        </optgroup>
        {others.length > 0 && (
          <optgroup label="放错位置的页，归入">
            {others.map((r) => (
              <option key={r.start} value={`${JOIN}${r.start}`}>
                归入材料 {materialNumber(sections, r)}（{docTypeLabel(r.type)}，第 {r.start} 页起）
              </option>
            ))}
          </optgroup>
        )}
      </NativeSelect>
      {index > 0 && (
        <button
          type="button"
          disabled={disabled}
          onClick={() => onMerge(index)}
          className="flex items-center gap-1 rounded-sm text-xs text-primary outline-none hover:underline focus-visible:ring-3 focus-visible:ring-ring/50 disabled:opacity-50"
        >
          <Undo2 className="h-3.5 w-3.5" />
          取消分开
        </button>
      )}
    </div>
  );
}
