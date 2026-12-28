// 每条登记的操作：编辑，以及「⋯」里的手动标记、撤销标记、撤销手动选择的案件、指派记录、删除；菜单底部写最后是谁改的
import { RowActions, type RowAction } from '@/components/layout/RowActions';
import type { RegisterEntry } from '@/lib/register';
import { shortTime } from '@/lib/short-time';

export interface EntryActions {
  onEdit: (entry: RegisterEntry) => void;
  onCheck: (entry: RegisterEntry) => void;
  onMark: (entry: RegisterEntry, mark: 'external' | 'ignored' | null) => void;
  onUnlink: (entry: RegisterEntry) => void;
  onHistory: (entry: RegisterEntry) => void;
  onDelete: (entry: RegisterEntry) => void;
}

interface EntryMenuProps extends Omit<EntryActions, 'onCheck'> {
  entry: RegisterEntry;
  today: string;
  busy: boolean;
}

export function EntryMenu(props: EntryMenuProps) {
  const { entry, today, busy, onEdit, onMark, onUnlink, onHistory, onDelete } = props;
  const marked = entry.status === 'external' || entry.status === 'ignored';
  const marks: RowAction[] = marked
    ? [
        {
          label: `撤销「${entry.status === 'external' ? '系统外完成' : '不用处理'}」`,
          onSelect: () => onMark(entry, null),
        },
      ]
    : [
        { label: '标为系统外完成', onSelect: () => onMark(entry, 'external') },
        { label: '标为不用处理', onSelect: () => onMark(entry, 'ignored') },
      ];
  const unlink = { label: '撤销手动选择的案件', onSelect: () => onUnlink(entry) };
  const history = { label: '指派记录', onSelect: () => onHistory(entry) };
  return (
    <RowActions
      name={entry.defendant}
      disabled={busy}
      primary={{ label: '编辑', onSelect: () => onEdit(entry) }}
      more={[
        ...marks,
        ...(entry.linked ? [unlink] : []),
        ...(entry.assignments.length ? [history] : []),
        { label: '删除', danger: true, onSelect: () => onDelete(entry) },
      ]}
      footer={`最后修改：${entry.updated_by ?? '—'}，${shortTime(entry.updated_at, today)}`}
    />
  );
}
