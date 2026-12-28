// 拆分合并文件的弹窗：左侧按份列出缩略图，右侧看大图；系统建议的分界预先填好，由律师核对调整后再拆。
// 动态加载（UploadStep 里 React.lazy）：PDF.js 只在律师点「拆分」后才下载。缩略图从浏览器里的文件直接画，不经服务器
import { Fragment, useEffect, useState } from 'react';
import { Loader2 } from 'lucide-react';
import { Button } from '@/components/ui/button';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import type { SplitTarget } from '@/hooks/useMaterialSplit';
import {
  joinSection,
  mergeWithPrevious,
  roots,
  setSectionType,
  splitAt,
  type Section,
} from '@/lib/material-split';
import { openLocalPdf, type PdfDocument } from '@/lib/pdf-document';
import { SplitPagePreview } from './SplitPagePreview';
import { SplitPageThumb } from './SplitPageThumb';
import { SplitSectionHeader } from './SplitSectionHeader';

interface MaterialSplitDialogProps {
  target: SplitTarget;
  submitting: boolean;
  error: string | null;
  /** 改划分 */
  onEdit: (update: (sections: Section[]) => Section[]) => void;
  onConfirm: () => void;
  onClose: () => void;
}

function useLocalPdf(file: File): { doc: PdfDocument | null; loadError: string | null } {
  const [doc, setDoc] = useState<PdfDocument | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  useEffect(() => {
    const pdf = openLocalPdf(file);
    let alive = true;
    pdf.promise.then(
      (d) => alive && setDoc(d),
      () => alive && setLoadError('这份文件无法预览，仍可按页码拆分'),
    );
    return () => {
      alive = false;
      setDoc(null);
      pdf.destroy();
    };
  }, [file]);
  return { doc, loadError };
}

export default function MaterialSplitDialog({
  target,
  submitting,
  error,
  onEdit,
  onConfirm,
  onClose,
}: MaterialSplitDialogProps) {
  const total = target.material.page_count;
  const { sections } = target;
  const count = roots(sections).length;
  const [page, setPage] = useState(1);
  const { doc, loadError } = useLocalPdf(target.file);
  const isStart = (p: number) => sections.some((s) => s.start === p);
  const split = (p: number) => {
    onEdit((s) => splitAt(s, p));
    setPage(p);
  };

  return (
    <Dialog open onOpenChange={(open) => !open && !submitting && onClose()}>
      <DialogContent
        showCloseButton={false}
        className="flex h-[90vh] flex-col sm:max-w-[min(1280px,calc(100%-2rem))]"
      >
        <DialogHeader>
          <DialogTitle className="truncate leading-normal">拆分《{target.material.filename}》</DialogTitle>
          <DialogDescription>
            {target.suggested &&
              (target.edited ? '已按您的改动更新，请核对。' : '系统已按标题预先分好，请核对。')}
            找到每份材料的首页，点「从此页分开」，再选好类型。放错位置的页先单独分开，再在类型里选「归入材料
            N」。拆分不会改动您电脑上的文件。
          </DialogDescription>
        </DialogHeader>

        <div className="grid min-h-0 flex-1 grid-cols-[minmax(0,1fr)] gap-4 md:grid-cols-[minmax(0,1.1fr)_minmax(0,1fr)]">
          <div className="grid min-h-0 auto-rows-max grid-cols-[repeat(auto-fill,120px)] content-start justify-center gap-3 overflow-y-auto rounded-lg border border-border p-3">
            {sections.map((seg, i) => (
              <Fragment key={seg.start}>
                <SplitSectionHeader
                  sections={sections}
                  index={i}
                  disabled={submitting}
                  onType={(at, type) => onEdit((s) => setSectionType(s, at, type))}
                  onJoin={(at, root) => onEdit((s) => joinSection(s, at, root))}
                  onMerge={(at) => onEdit((s) => mergeWithPrevious(s, at))}
                />
                {Array.from({ length: seg.end - seg.start + 1 }, (_, k) => seg.start + k).map((p) => (
                  <SplitPageThumb
                    key={p}
                    doc={doc}
                    page={p}
                    selected={p === page}
                    isStart={isStart(p)}
                    disabled={submitting}
                    onSelect={setPage}
                    onSplit={split}
                  />
                ))}
              </Fragment>
            ))}
          </div>
          <SplitPagePreview
            doc={doc}
            loadError={loadError}
            page={page}
            total={total}
            isStart={isStart(page)}
            disabled={submitting}
            onPage={setPage}
            onSplit={split}
          />
        </div>

        {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
        <DialogFooter className="sm:items-center">
          <span className="mr-auto text-xs text-muted-foreground">
            {count > 1 ? `将拆成 ${count} 份材料` : '还没有分开，请先找到第二份材料的首页'}
          </span>
          <Button variant="outline" disabled={submitting} onClick={onClose}>取消</Button>
          <Button disabled={submitting || count < 2} onClick={onConfirm}>
            {submitting && <Loader2 className="h-4 w-4 animate-spin" />}
            {submitting ? '正在拆分…' : '确认拆分'}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
