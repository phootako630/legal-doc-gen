// 审核工作区里选中了哪个字段、右侧显示哪个标签、抽屉开没开。点字段表、按方向键、点「需处理」清单都经这里选中
import { useState } from 'react';
import type { SidebarTab } from '@/components/review/ReviewSidebar';
import { useMaterialViewReporter } from '@/hooks/useMaterialViewReporter';
import type { SelectVia } from '@/lib/material-view-report';
import { selectField } from '@/lib/review-workspace';

export function useFieldSelection(runId: string) {
  const [selectedKey, setSelectedKey] = useState<string | null>(null);
  const [tab, setTab] = useState<SidebarTab>('overview');
  const [drawerOpen, setDrawerOpen] = useState(false);
  // 从「需处理」清单点来的：字段表据此滚到这一行（见 FieldTable 的 jump）
  const [jump, setJump] = useState<{ key: string } | null>(null);
  // 「查看字段材料」：点击立即报，键盘切换停留约 1 秒才报（#258）
  const viewReporter = useMaterialViewReporter(runId);

  const select = (key: string, via: SelectVia = 'click') => {
    const next = selectField(selectedKey, key);
    setSelectedKey(next.selectedKey);
    setTab('material');
    setDrawerOpen(true); // 抽屉档（<1280）点字段时滑出；并排档无效果，进入抽屉档时会先收起
    viewReporter.selected(key, next.reportField, via);
  };
  const jumpTo = (key: string) => {
    select(key);
    setJump({ key });
  };

  return { selectedKey, tab, setTab, drawerOpen, setDrawerOpen, jump, select, jumpTo };
}
