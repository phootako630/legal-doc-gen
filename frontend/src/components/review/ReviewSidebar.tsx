// 审核页右侧侧栏（审核工作区，#246）：「材料」「核对结果」「重点提示」三个标签，律师点字段自动切到「材料」。
import { Suspense, lazy } from 'react';
import { cn } from '@/lib/utils';
import { Card } from '@/components/ui/card';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import { ValidationReport } from './ValidationReport';
import { HighlightList } from './HighlightList';
import { MaterialLoading } from './MaterialLoadStatus';
import { AttentionPanel } from './prototype/AttentionPanel';
import { FormattedReport } from './prototype/FormattedReport';
import type { AttentionGroups } from '@/lib/prototype-attention-groups';
import type { Variant } from './prototype/VariantSwitcher';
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
  /**
   * 标题条上的来源说明全文（lib/review-workspace 的 panelFieldSource），与左侧「来源」一栏同一份；断点页不传：
   * 候选值的来源由下面的来源标签显示
   */
  fieldSource?: string | null;
}

interface ReviewSidebarProps {
  caseState: CaseState;
  /** 「系统核对」显示的结论：律师改字段后重算的（#216） */
  live: LiveValidations;
  workspace: SidebarWorkspace;
  /** 审核工作区布局容器给的尺寸类（#257：并排时撑满分出的宽度，抽屉里撑满高度） */
  className?: string;
  /** 【原型】核对结果的方案；断点页不传，保持现状 */
  prototype?: { variant: Variant; groups: AttentionGroups; onSelect: (key: string) => void };
}

export function ReviewSidebar({ caseState, live, workspace, className, prototype }: ReviewSidebarProps) {
  const variant = prototype?.variant ?? 'now';
  return (
    <Card role="complementary" className={cn('min-h-0 p-4 xl:h-workspace xl:min-h-[520px]', className)}>
      <Tabs
        value={workspace.tab}
        onValueChange={(v) => workspace.onTabChange(v as SidebarTab)}
        className="flex min-h-0 flex-1 flex-col gap-3"
      >
        <TabsList className="w-full">
          <TabsTrigger value="material" className="flex-1 text-xs">材料</TabsTrigger>
          <TabsTrigger value="report" className="flex-1 text-xs">
            {prototype && variant === 'A' ? `需处理（${prototype.groups.total}）` : '核对结果'}
          </TabsTrigger>
          {variant !== 'A' && <TabsTrigger value="highlight" className="flex-1 text-xs">重点提示</TabsTrigger>}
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
        <TabsContent value="report" className="min-h-0 flex-1 overflow-y-auto">
          {prototype && variant === 'A' ? (
            <AttentionPanel groups={prototype.groups} onSelect={prototype.onSelect} />
          ) : (
            <ValidationReport
              report={caseState.validation_report}
              validations={live.validations}
              edited={live.edited}
              stale={live.stale}
              body={variant === 'B' ? <FormattedReport report={caseState.validation_report} /> : undefined}
            />
          )}
        </TabsContent>
        <TabsContent value="highlight" className="min-h-0 flex-1 overflow-y-auto">
          <HighlightList highlightList={caseState.highlight_list} edited={live.edited} />
        </TabsContent>
      </Tabs>
    </Card>
  );
}
