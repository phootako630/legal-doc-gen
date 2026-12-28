// 缺失字段的材料面板内容（#254）：提示「系统没有找到这一项」，列出每份上传材料系统读过 / 没读过的页，律师点页码
// 跳到那一页自己找。没读过的页（页数上限没识别、退回去用的扫描文字层页等）排在前面、用琥珀色提示：律师最该去那里找。
// 面板打不开的材料（暂存开关关闭时的文字版 PDF）也列出、名字旁标「无法在线打开」，只列页、不能点（藏起来律师会以为材料没上传）。
// 律师点了页码就显示那一页（怎么显示由 MaterialPanel 经 renderPage 给出；Word 显示系统读出的文字，#247），可返回列表。
import { useState, type ReactNode } from 'react';
import { ArrowLeft, SearchX } from 'lucide-react';
import { Button } from '@/components/ui/button';
import {
  missingFieldPageView,
  type MaterialMissingView,
  type MaterialPageView,
  type MissingMaterialView,
} from '@/lib/review-workspace';

/** 换字段时由调用方用 key 重置，回到列表 */
export default function MissingField({
  view,
  renderPage,
}: {
  view: MaterialMissingView;
  renderPage: (page: MaterialPageView) => ReactNode;
}) {
  const [picked, setPicked] = useState<{ url: string; page: number; word: boolean } | null>(null);
  if (!picked) {
    return (
      <MissingFieldMaterials
        view={view}
        onPick={(url, page, word) => setPicked({ url, page, word })}
      />
    );
  }
  return (
    <div className="flex h-full min-h-0 flex-col gap-2">
      <Button variant="ghost" size="xs" className="self-start" onClick={() => setPicked(null)}>
        <ArrowLeft />
        返回已读取 / 未读取的页
      </Button>
      <div className="flex-1">
        {renderPage(missingFieldPageView(view, picked.url, picked.page, picked.word))}
      </div>
    </div>
  );
}

function MissingFieldMaterials({
  view,
  onPick,
}: {
  view: MaterialMissingView;
  onPick: (materialUrl: string, page: number, word: boolean) => void;
}) {
  // 列表撑满剩余高度、在自己框里滚动；h-50 只是放不下时的最小高度（见 FieldHeading）
  return (
    <div className="flex h-50 min-h-full flex-col gap-3 overflow-auto text-sm">
      <div className="flex items-center gap-2 rounded-md border border-status-missing-border bg-status-missing-bg px-3 py-2 text-status-missing">
        <SearchX className="h-4 w-4 shrink-0" />
        <span className="font-medium">{view.message}</span>
      </div>
      {view.materials.length === 0 ? (
        <p className="text-muted-foreground">本案没有上传材料的读取记录</p>
      ) : (
        <>
          <p className="text-xs text-muted-foreground">系统已读取和未读取的材料页如下，点击页码查看。</p>
          {view.materials.map((m, i) => (
            <MaterialPages key={i} material={m} onPick={onPick} />
          ))}
        </>
      )}
    </div>
  );
}

function MaterialPages({
  material,
  onPick,
}: {
  material: MissingMaterialView;
  onPick: (materialUrl: string, page: number, word: boolean) => void;
}) {
  const { name, materialUrl, read, unread, tag, word = false } = material;
  const pick = (url: string, page: number) => onPick(url, page, word);
  return (
    <section className="flex flex-col gap-1.5 rounded-lg border border-border px-3 py-2">
      <h4 className="flex flex-wrap items-center gap-1.5 text-xs font-medium">
        <span className="break-all">{name}</span>
        {tag && (
          <span className="rounded-sm border border-border px-1.5 py-0.5 font-normal text-muted-foreground">{tag}</span>
        )}
      </h4>
      <PageRow label="未读取" pages={unread} url={materialUrl} onPick={pick} emphasize />
      <PageRow label="已读取" pages={read} url={materialUrl} onPick={pick} />
    </section>
  );
}

function PageRow({
  label,
  pages,
  url,
  onPick,
  emphasize = false,
}: {
  label: string;
  pages: number[];
  url?: string;
  onPick: (materialUrl: string, page: number) => void;
  emphasize?: boolean;
}) {
  // 没读过不是错误：用琥珀色（同「待核实」）提示，红色留给缺失、冲突和错误（PR #299 维护者决定第 2 点）
  const tone = emphasize ? 'text-status-review' : 'text-muted-foreground';
  return (
    <div className="flex flex-wrap items-center gap-1 text-xs">
      <span className={`w-12 shrink-0 ${tone}`}>{label}</span>
      {pages.length === 0 && <span className="text-muted-foreground">无</span>}
      {pages.map((p) =>
        url ? (
          <Button
            key={p}
            variant="outline"
            size="xs"
            className={emphasize ? 'border-status-review-border' : undefined}
            aria-label={`查看${label}的材料第 ${p} 页`}
            onClick={() => onPick(url, p)}
          >
            第 {p} 页
          </Button>
        ) : (
          <span key={p} className="px-1 tabular-nums">
            第 {p} 页
          </span>
        ),
      )}
    </div>
  );
}
