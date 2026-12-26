// 冲突字段的材料面板内容（#255）：按来源分小标签（如「审批表 第 1 页 / 合同 第 3 页」），律师逐个切换查看。
// 能跳页的来源显示那一页（怎么显示由 MaterialPanel 经 renderPage 给出，框与提示口径同单一定位）；定不到页的来源、
// 升级前会话里没有结构化来源的候选值，显示出处文字。断点选择时显示律师点的那个候选值的来源。
// 显示哪些标签、各显示什么由视图模型（lib/review-workspace）给出，这里只记律师当前切到哪个标签。
import { useState, type ReactNode } from 'react';
import { GitCompareArrows } from 'lucide-react';
import { cn } from '@/lib/utils';
import type { MaterialConflictView, MaterialPageView } from '@/lib/review-workspace';

interface ConflictSourcesProps {
  view: MaterialConflictView;
  renderPage: (page: MaterialPageView, source?: string) => ReactNode;
}

export default function ConflictSources(props: ConflictSourcesProps) {
  const { view } = props;
  // key：换字段、换候选值时回到视图模型给的标签
  const key = [view.fieldKey, view.message, ...view.tabs.map((t) => t.label)].join('|');
  return <SourceTabs key={key} {...props} />;
}

function SourceTabs({ view, renderPage }: ConflictSourcesProps) {
  const [active, setActive] = useState(view.active);
  const tab = view.tabs[active] ?? view.tabs[0];
  return (
    <div className="flex h-full min-h-0 flex-col gap-2">
      <p
        role="note"
        className="flex items-center gap-2 rounded-md border border-status-conflict-border bg-status-conflict-bg px-3 py-2 text-sm text-status-conflict"
      >
        <GitCompareArrows className="h-4 w-4 shrink-0" />
        {view.message}
      </p>
      <div role="tablist" aria-label="来源" className="flex flex-wrap gap-1.5">
        {view.tabs.map((t, i) => (
          <button
            key={`${t.sourceField ?? 'text'}:${i}`}
            type="button"
            role="tab"
            aria-selected={t === tab}
            title={t.label}
            onClick={() => setActive(i)}
            className={cn(
              'max-w-full truncate rounded-md border px-2.5 py-1 text-xs',
              t === tab
                ? 'border-primary bg-primary/5 font-medium text-foreground'
                : 'border-border bg-white text-muted-foreground hover:border-primary hover:text-foreground',
            )}
          >
            {t.label}
          </button>
        ))}
      </div>
      <div role="tabpanel" className="min-h-0 flex-1">
        {tab.page ? (
          renderPage(tab.page, tab.sourceField ?? undefined)
        ) : (
          <p className="whitespace-pre-wrap rounded-md border bg-muted/30 px-3 py-2 text-sm text-foreground">
            {tab.text}
          </p>
        )}
      </div>
    </div>
  );
}
