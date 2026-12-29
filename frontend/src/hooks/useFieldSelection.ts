// 审核工作区里选中了哪个字段、右侧显示哪个标签、抽屉开没开。点字段表、按方向键、点「需处理」清单都经这里选中
// （选中后各项变成什么见 lib/review-workspace 的 selectField、jumpToField）
import { useState } from 'react';
import { useMaterialViewReporter } from '@/hooks/useMaterialViewReporter';
import type { SelectVia } from '@/lib/material-view-report';
import { jumpToField, selectField, type FieldSelection, type SidebarTab } from '@/lib/review-workspace';

export function useFieldSelection(runId: string) {
  const [selectedKey, setSelectedKey] = useState<string | null>(null);
  const [tab, setTab] = useState<SidebarTab>('overview');
  const [drawerOpen, setDrawerOpen] = useState(false);
  // 从「需处理」清单点来的：字段表据此滚到这一行（见 FieldTable 的 jump）
  const [jump, setJump] = useState<FieldSelection['jump']>(null);
  // 「查看字段材料」：点击立即报，键盘切换停留约 1 秒才报（#258）
  const viewReporter = useMaterialViewReporter(runId);

  const apply = (next: FieldSelection, via: SelectVia) => {
    setSelectedKey(next.selectedKey);
    setTab(next.tab);
    setDrawerOpen(next.drawerOpen);
    setJump(next.jump);
    viewReporter.selected(next.selectedKey, next.reportField, via);
  };
  const select = (key: string, via: SelectVia = 'click') => apply(selectField(selectedKey, key), via);
  const jumpTo = (key: string) => apply(jumpToField(selectedKey, key), 'click');

  return { selectedKey, tab, setTab, drawerOpen, setDrawerOpen, jump, select, jumpTo };
}
