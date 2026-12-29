// 审核页右侧侧栏（审核工作区，#246）：「材料」与另一个标签——审核页是「需处理」清单（#586），
// 断点页是「核对结果」。律师点字段自动切到「材料」。
import { Suspense, lazy, type ReactNode } from 'react';
import { cn } from '@/lib/utils';
import { Card } from '@/components/ui/card';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import { MaterialLoading } from './MaterialLoadStatus';
import type { MaterialPanelView } from '@/lib/review-workspace';
import type { CaseState, FieldStatus } from '@/lib/types';

// PDF.js 只在进入审核页时才下载（单独的 chunk）
const MaterialPanel = lazy(() => import('./MaterialPanel'));

export type SidebarTab = 'overview' | 'material';

/** 工作区状态：当前标签与材料面板显示的内容 */
export interface SidebarWorkspace {
  tab: SidebarTab;
  onTabChange: (tab: SidebarTab) => void;
  material: MaterialPanelView;
  /** 材料面板标题条上写的当前字段值（与左侧字段表这一行相同；断点页是律师点的候选值）；没有值时为 null */
  fieldValue: string | null;
  /**
   * 标题条字段名旁的状态小标：与左侧字段表这一行显示的状态相同（lib/review-workspace 的 panelFieldStatus），正常值
   * 不出标；断点页不传：候选值是待律师选的提议，不是字段表里的一行，没有状态可标
   */
  fieldStatus?: FieldStatus | null;
  /**
   * 标题条上的来源说明全文（lib/review-workspace 的 panelFieldSource），与左侧「来源」一栏同一份；断点页不传：
   * 候选值的来源由下面的来源标签显示
   */
  fieldSource?: string | null;
}

interface ReviewSidebarProps {
  caseState: CaseState;
  /** 「材料」以外的那个标签 */
  overview: { label: string; content: ReactNode };
  workspace: SidebarWorkspace;
  /** 审核工作区布局容器给的尺寸类（#257：并排时撑满分出的宽度，抽屉里撑满高度） */
  className?: string;
}

export function ReviewSidebar({ caseState, overview, workspace, className }: ReviewSidebarProps) {
  return (
    <Card role="complementary" className={cn('min-h-0 p-4 xl:h-workspace xl:min-h-[520px]', className)}>
      <Tabs
        value={workspace.tab}
        onValueChange={(v) => workspace.onTabChange(v as SidebarTab)}
        className="flex min-h-0 flex-1 flex-col gap-3"
      >
        <TabsList className="w-full">
          <TabsTrigger value="material" className="flex-1 text-xs">材料</TabsTrigger>
          <TabsTrigger value="overview" className="flex-1 text-xs">{overview.label}</TabsTrigger>
        </TabsList>
        {/* 切到别的标签再回来不重新下载材料 */}
        <TabsContent value="material" keepMounted className="min-h-0 flex-1">
          <Suspense fallback={<MaterialLoading />}>
            <MaterialPanel
              view={workspace.material}
              fieldValue={workspace.fieldValue}
              fieldStatus={workspace.fieldStatus ?? null}
              fieldSource={workspace.fieldSource ?? null}
              merged={caseState.merged_materials}
            />
          </Suspense>
        </TabsContent>
        {/* 点清单里的名称会切到「材料」，回来时停在原处，接着处理下一项 */}
        <TabsContent value="overview" keepMounted className="min-h-0 flex-1 overflow-y-auto">
          {overview.content}
        </TabsContent>
      </Tabs>
    </Card>
  );
}
