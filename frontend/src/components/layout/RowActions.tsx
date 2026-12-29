// 表格「操作」一格：最常用的一项（要二选一时是两项）写成按钮，其余收进「⋯」菜单；作废、停用、删除等在菜单里标红
import { useId } from 'react';
import { Ellipsis, Loader2 } from 'lucide-react';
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
  /** 正在做这一项：显示转圈 */
  pending?: boolean;
}

interface RowActionsProps {
  /** 这一行是谁、哪一条：读屏时分得清各行的按钮 */
  name: string;
  primary: RowAction;
  /** 每一行都要在两项里选一项时，第二项也写成按钮，不藏进「⋯」 */
  second?: RowAction;
  /** 没有别的操作时不显示「⋯」 */
  more?: RowAction[];
  disabled: boolean;
  /** 菜单底部的说明，如最后修改人 */
  footer?: string;
}

export function RowActions({
  name,
  primary,
  second,
  more = [],
  disabled,
  footer,
}: RowActionsProps) {
  const footerId = useId();
  return (
    <div className="flex justify-end gap-2">
      {[primary, ...(second ? [second] : [])].map((a) => (
        <Button
          key={a.label}
          size="sm"
          variant="outline"
          disabled={disabled}
          aria-label={`${a.label}：${name}`}
          onClick={a.onSelect}
        >
          {a.pending && <Loader2 className="animate-spin" />}
          {a.label}
        </Button>
      ))}
      {more.length > 0 && (
        <DropdownMenu>
          <DropdownMenuTrigger
            disabled={disabled}
            aria-label={`更多操作：${name}`}
            render={<Button size="icon-sm" variant="ghost" />}
          >
            {more.some((a) => a.pending) ? <Loader2 className="animate-spin" /> : <Ellipsis />}
          </DropdownMenuTrigger>
          {/* 说明不是菜单项，读屏在菜单里走不到，所以挂到菜单的描述上 */}
          <DropdownMenuContent
            align="end"
            className="w-auto min-w-40"
            aria-describedby={footer ? footerId : undefined}
          >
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
              <p
                id={footerId}
                className="mt-1 border-t border-border px-1.5 pt-1.5 pb-1 text-xs text-muted-foreground"
              >
                {footer}
              </p>
            )}
          </DropdownMenuContent>
        </DropdownMenu>
      )}
    </div>
  );
}
