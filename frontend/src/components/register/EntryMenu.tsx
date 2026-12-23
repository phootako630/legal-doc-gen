// 每条登记的操作：编辑，以及「更多」里的手动标记、撤销标记、撤销人工对应、删除
import { Menu } from '@base-ui/react/menu';
import { Ellipsis } from 'lucide-react';
import { Button } from '@/components/ui/button';
import type { RegisterEntry } from '@/lib/register';
import { cn } from '@/lib/utils';

export interface EntryActions {
  onEdit: (entry: RegisterEntry) => void;
  onCheck: (entry: RegisterEntry) => void;
  onMark: (entry: RegisterEntry, mark: 'external' | 'ignored' | null) => void;
  onUnlink: (entry: RegisterEntry) => void;
  onDelete: (entry: RegisterEntry) => void;
}

interface EntryMenuProps extends EntryActions {
  entry: RegisterEntry;
  busy: boolean;
}

const ITEM =
  'cursor-pointer rounded px-2 py-1.5 outline-none select-none data-highlighted:bg-muted';

export function EntryMenu({ entry, busy, onEdit, onMark, onUnlink, onDelete }: EntryMenuProps) {
  const marked = entry.status === 'external' || entry.status === 'ignored';
  return (
    <div className="flex justify-end gap-1">
      <Button
        size="sm"
        variant="outline"
        disabled={busy}
        aria-label={`编辑：${entry.defendant}`}
        onClick={() => onEdit(entry)}
      >
        编辑
      </Button>
      <Menu.Root>
        <Menu.Trigger
          disabled={busy}
          aria-label={`更多操作：${entry.defendant}`}
          render={<Button size="icon-sm" variant="outline" />}
        >
          <Ellipsis />
        </Menu.Trigger>
        <Menu.Portal>
          <Menu.Positioner sideOffset={4} align="end" className="z-50">
            <Menu.Popup className="min-w-40 rounded-lg bg-popover p-1 text-sm text-popover-foreground shadow-md ring-1 ring-foreground/10 outline-none">
              {marked ? (
                <Menu.Item className={ITEM} onClick={() => onMark(entry, null)}>
                  撤销「{entry.status === 'external' ? '系统外完成' : '不用处理'}」
                </Menu.Item>
              ) : (
                <>
                  <Menu.Item className={ITEM} onClick={() => onMark(entry, 'external')}>
                    标为系统外完成
                  </Menu.Item>
                  <Menu.Item className={ITEM} onClick={() => onMark(entry, 'ignored')}>
                    标为不用处理
                  </Menu.Item>
                </>
              )}
              {entry.linked && (
                <Menu.Item className={ITEM} onClick={() => onUnlink(entry)}>
                  撤销人工对应的案件
                </Menu.Item>
              )}
              <Menu.Item className={cn(ITEM, 'text-destructive')} onClick={() => onDelete(entry)}>
                删除
              </Menu.Item>
            </Menu.Popup>
          </Menu.Positioner>
        </Menu.Portal>
      </Menu.Root>
    </div>
  );
}
