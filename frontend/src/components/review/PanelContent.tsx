// 材料面板里材料页以外的内容：缺失字段的读过 / 没读过页（MissingField）、冲突来源（ConflictSources，#255）、
// 多份材料同等命中的候选材料（SameHitMaterials，#256），以及只显示一句提示的情形（没有定位、派生字段等）。
// 律师修改后的「已修改为 ××」（#256）由提示层 MaterialNotice 叠在上方。点开的材料页怎么显示由 MaterialPanel
// 经 renderPage 给出（PDF 页面渲染与画框都在那里）。
import type { ReactNode } from 'react';
import type { MaterialPageView, MaterialPanelView } from '@/lib/review-workspace';
import ConflictSources from './ConflictSources';
import MaterialNotice from './MaterialNotice';
import MissingField from './MissingField';
import SameHitMaterials from './SameHitMaterials';

interface PanelContentProps {
  view: Exclude<MaterialPanelView, MaterialPageView>;
  /** source：冲突字段当前切到的来源，同一份材料的同一页也要分清是哪个来源 */
  renderPage: (page: MaterialPageView, source?: string) => ReactNode;
}

export default function PanelContent({ view, renderPage }: PanelContentProps) {
  return <MaterialNotice notes={view.notes}>{body(view, renderPage)}</MaterialNotice>;
}

function body(view: PanelContentProps['view'], renderPage: PanelContentProps['renderPage']) {
  // key：换字段时回到读过 / 没读过页列表、回到第一份候选材料
  if (view.kind === 'missing') {
    return <MissingField key={view.fieldKey} view={view} renderPage={renderPage} />;
  }
  if (view.kind === 'conflict') return <ConflictSources view={view} renderPage={renderPage} />;
  if (view.kind === 'same_hit') {
    return <SameHitMaterials key={view.fieldKey} view={view} renderPage={renderPage} />;
  }
  return (
    <div className="flex h-full min-h-40 items-center justify-center px-4 text-center text-sm text-muted-foreground">
      {view.message}
    </div>
  );
}
