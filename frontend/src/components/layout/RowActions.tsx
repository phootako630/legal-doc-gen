// 表格「操作」一格：最常用的一项写成按钮，其余收进「⋯」菜单；作废、停用、删除等在菜单里标红
import { Ellipsis } from 'lucide-react';
import { Button } from '@/components/ui/button';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';

export interface RowAction {
  label: string;
  onSelect: () => void;
  danger?: boolean;
}

interface RowActionsProps {
  /** 这一行是谁、哪一条：读屏时分得清各行的按钮 */
  name: string;
  primary: RowAction;
  more: RowAction[];
  disabled: boolean;
  /** 菜单底部的说明，如最后修改人 */
  footer?: string;
}

export function RowActions({ name, primary, more, disabled, footer }: RowActionsProps) {
  return (
    <div className="flex justify-end gap-1">
      <Button
        size="sm"
        variant="outline"
        disabled={disabled}
        aria-label={`${primary.label}：${name}`}
        onClick={primary.onSelect}
      >
        {primary.label}
      </Button>
      <DropdownMenu>
        <DropdownMenuTrigger
          disabled={disabled}
          aria-label={`更多操作：${name}`}
          render={<Button size="icon-sm" variant="ghost" />}
        >
          <Ellipsis />
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end" className="w-auto min-w-40">
          {more.map((a) => (
            <DropdownMenuItem
              key={a.label}
              variant={a.danger ? 'destructive' : 'default'}
              onClick={a.onSelect}
            >
              {a.label}
            </DropdownMenuItem>
          ))}
          {footer && (
            <p className="mt-1 border-t border-border px-1.5 pt-1.5 pb-1 text-xs text-muted-foreground">
              {footer}
            </p>
          )}
        </DropdownMenuContent>
      </DropdownMenu>
    </div>
  );
}
