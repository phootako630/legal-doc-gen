// 审核工作区键盘逐项核对（#258）：字段表上 ↑ / ↓ 切换字段（材料面板跟着跳）、回车编辑当前字段。
// 按什么键做什么由 lib/review-workspace 的 fieldKeyAction 决定；这里只读焦点位置、调用字段行的聚焦与编辑。
import { useCallback, useRef, type KeyboardEvent } from 'react';
import type { SelectVia } from '@/lib/material-view-report';
import { fieldKeyAction, type FieldKeyTarget } from '@/lib/review-workspace';

/** 字段行交给字段表的操作：键盘选中后把焦点移到这一行，回车时开始编辑 */
export interface FieldRowHandle {
  focus: () => void;
  startEdit: () => void;
}

/** 焦点在输入框里算正在编辑；在按钮、链接上交给它们自己响应回车 */
function keyTarget(el: EventTarget): FieldKeyTarget {
  if (!(el instanceof HTMLElement)) return 'other';
  if (
    el.isContentEditable ||
    el instanceof HTMLTextAreaElement ||
    el instanceof HTMLInputElement ||
    el instanceof HTMLSelectElement
  ) {
    return 'text';
  }
  return el.closest('button, a[href]') ? 'control' : 'other';
}

/**
 * order：审核页显示的字段 key（按显示顺序）。
 * 返回 focusRow(key) 供别处跳到某一行；rowRef(key) 给每个字段行登记操作，onKeyDown 挂在字段表的滚动容器上——只在焦点落在字段表里时生效，
 * 不抢材料面板、分隔条等处的方向键。
 */
export function useFieldKeyboard(
  order: readonly string[],
  selectedKey: string | null,
  onSelect: (key: string, via?: SelectVia) => void,
) {
  const rows = useRef(new Map<string, FieldRowHandle>());

  const rowRef = useCallback(
    (key: string) => (handle: FieldRowHandle | null) => {
      if (handle) rows.current.set(key, handle);
      else rows.current.delete(key);
    },
    [],
  );

  const onKeyDown = (e: KeyboardEvent) => {
    // 带修饰键的组合（如 Shift+回车换行、Alt+↑）不当作逐项核对
    if (e.altKey || e.ctrlKey || e.metaKey || e.shiftKey) return;
    const action = fieldKeyAction({ order, selectedKey, key: e.key, target: keyTarget(e.target) });
    if (!action) return;
    e.preventDefault(); // 不让方向键同时滚动表格（到首尾停在原处时也一样）
    if (action.kind === 'select') {
      onSelect(action.key, 'keyboard');
      rows.current.get(action.key)?.focus();
    } else if (action.kind === 'edit') {
      rows.current.get(action.key)?.startEdit();
    }
  };

  /** 从别处（「需处理」清单）选中字段：滚到这一行并把焦点交给它，可接着用方向键 */
  const focusRow = useCallback((key: string) => rows.current.get(key)?.focus(), []);

  return { rowRef, onKeyDown, focusRow };
}
