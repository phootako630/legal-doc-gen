// 多份材料同等命中的字段的材料面板内容（#256）：顶部说明（经提示层 MaterialNotice，文字见 sameHitMessage）另有几份材料同样命中、请律师核对，
// 按候选材料分小标签（后端标了 chosen 的排第一并带「系统所选」或「抽取时所写」，没标时都只是按上传顺序），律师逐份切换查看。能查看的显示命中页（怎么显示由 MaterialPanel 经
// renderPage 给出，框与画框说明口径同单一定位），打不开的显示原因。显示哪些标签由视图模型（lib/review-workspace）
// 给出，这里只记律师当前切到哪一份。
import { useState, type ReactNode } from 'react';
import { cn } from '@/lib/utils';
import type { MaterialPageView, MaterialSameHitView } from '@/lib/review-workspace';
import MaterialNotice from './MaterialNotice';

interface SameHitMaterialsProps {
  view: MaterialSameHitView;
  renderPage: (page: MaterialPageView) => ReactNode;
}

/** 换字段时由调用方用 key 重置，回到第一份（后端标了 chosen 时就是它） */
export default function SameHitMaterials({ view, renderPage }: SameHitMaterialsProps) {
  const [active, setActive] = useState(0);
  const tab = view.tabs[active] ?? view.tabs[0];
  // 顶部说明走提示层 MaterialNotice，与材料页上方其余说明同一样式
  return (
    <MaterialNotice notice={view.message}>
      <div className="flex h-full min-h-0 flex-col gap-2">
        <div role="tablist" aria-label="同样命中的材料" className="flex flex-wrap gap-1.5">
          {view.tabs.map((t, i) => (
            <button
              key={`${t.label}:${i}`}
              type="button"
              role="tab"
              aria-selected={t === tab}
              title={t.label}
              onClick={() => setActive(i)}
              className={cn(
                'max-w-full truncate rounded-md border px-2.5 py-1 text-xs',
                t === tab
                  ? 'border-primary bg-primary/5 font-medium text-foreground'
                  : 'border-border bg-white text-muted-foreground',
                t !== tab && 'hover:border-primary hover:text-foreground',
              )}
            >
              {t.label}
            </button>
          ))}
        </div>
        <div role="tabpanel" className="min-h-0 flex-1">
          {tab.page ? (
            renderPage(tab.page)
          ) : (
            <p className="rounded-md border bg-muted/30 px-3 py-2 text-sm text-muted-foreground">
              {tab.text}
            </p>
          )}
        </div>
      </div>
    </MaterialNotice>
  );
}
