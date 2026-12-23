// 审核页右侧侧栏（审核工作区，#246）：「材料」「校验报告」「高亮列表」三个标签，律师点字段自动切到「材料」。
import { Suspense, lazy } from 'react';
import { Loader2 } from 'lucide-react';
import { cn } from '@/lib/utils';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import { ValidationReport } from './ValidationReport';
import { HighlightList } from './HighlightList';
import type { LiveValidations } from '@/lib/live-validations';
import type { MaterialPanelView } from '@/lib/review-workspace';
import type { CaseState, FieldStatus } from '@/lib/types';

// PDF.js 只在进入审核页时才下载（单独的 chunk）
const MaterialPanel = lazy(() => import('./MaterialPanel'));

export type SidebarTab = 'report' | 'highlight' | 'material';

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
}

interface ReviewSidebarProps {
  caseState: CaseState;
  /** 「系统自动校验」显示的结论：律师改字段后重算的（#216） */
  live: LiveValidations;
  workspace: SidebarWorkspace;
  /** 审核工作区布局容器给的尺寸类（#257：并排时撑满分出的宽度，抽屉里撑满高度） */
  className?: string;
}

const ASIDE =
  'flex min-h-0 flex-col overflow-hidden rounded-xl bg-card p-4 shadow-sm ring-1 ring-foreground/10 xl:h-[calc(100vh-var(--spacing-header)-9rem)] xl:min-h-[520px]';

export function ReviewSidebar({ caseState, live, workspace, className }: ReviewSidebarProps) {
  return (
    <aside className={cn(ASIDE, className)}>
      <Tabs
        value={workspace.tab}
        onValueChange={(v) => workspace.onTabChange(v as SidebarTab)}
        className="flex min-h-0 flex-1 flex-col"
      >
        <TabsList className="w-full">
          <TabsTrigger value="material" className="flex-1 text-xs">材料</TabsTrigger>
          <TabsTrigger value="report" className="flex-1 text-xs">校验报告</TabsTrigger>
          <TabsTrigger value="highlight" className="flex-1 text-xs">高亮列表</TabsTrigger>
        </TabsList>
        {/* 切到别的标签再回来不重新下载材料 */}
        <TabsContent value="material" keepMounted className="mt-3 min-h-0 flex-1">
          <Suspense
            fallback={
              <div className="flex h-40 items-center justify-center gap-2 text-sm text-muted-foreground">
                <Loader2 className="h-4 w-4 animate-spin" />
                正在加载材料面板…
              </div>
            }
          >
            <MaterialPanel
              view={workspace.material}
              fieldValue={workspace.fieldValue}
              fieldStatus={workspace.fieldStatus ?? null}
              merged={caseState.merged_materials}
            />
          </Suspense>
        </TabsContent>
        <TabsContent value="report" className="mt-3 min-h-0 flex-1 overflow-y-auto">
          <ValidationReport
            report={caseState.validation_report}
            validations={live.validations}
            edited={live.edited}
            stale={live.stale}
          />
        </TabsContent>
        <TabsContent value="highlight" className="mt-3 min-h-0 flex-1 overflow-y-auto">
          <HighlightList highlightList={caseState.highlight_list} edited={live.edited} />
        </TabsContent>
      </Tabs>
    </aside>
  );
}
