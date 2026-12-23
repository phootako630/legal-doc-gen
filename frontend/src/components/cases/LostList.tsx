// 逐项列出没存上的修改、没生效的选择：案件页的说明与离开前的弹窗共用
import type { LostNotice } from '@/lib/conflict-notice';
import { fieldNameMap } from '@/lib/field-map';

export function LostList({ notice: { kind, lost } }: { notice: LostNotice }) {
  const blank = kind === 'edits' ? '（清空）' : '（留空）';
  return (
    <ul className="mt-1 list-disc space-y-0.5 pl-5">
      {Object.entries(lost).map(([key, value]) => (
        <li key={key} className="break-words">
          {fieldNameMap[key] ?? '其他字段'}：{value.trim() || blank}
        </li>
      ))}
    </ul>
  );
}
