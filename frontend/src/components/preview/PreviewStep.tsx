// 第四步：预览与下载——左侧 A4 预览起诉状全文（高亮标记着色），右侧吸顶面板：提醒计数、图例、下载 Word 与返回
import { Button } from '@/components/ui/button';
import { Download, ArrowLeft, FilePlus2 } from 'lucide-react';
import { ComplaintPreview } from './ComplaintPreview';
import { PreviewMarksPanel } from './PreviewMarksPanel';
import { downloadComplaint } from '@/lib/complaint-docx';
import { countComplaintMarks, missingNotes } from '@/lib/complaint-marks';
import type { GeneratedComplaint } from '@/lib/types';

interface PreviewStepProps {
  complaint: GeneratedComplaint;
  onBack: () => void;
  /** 开始新案件：当前案件仍在「我的案件」里 */
  onNewCase: () => void;
}

export function PreviewStep({ complaint, onBack, onNewCase }: PreviewStepProps) {
  const marks = countComplaintMarks(complaint.text);

  return (
    <div className="grid items-start gap-4 lg:grid-cols-[minmax(0,1fr)_320px]">
      {/* 灰色托盘衬托 A4 纸张；@container：纸张字号随托盘宽度缩放 */}
      <section
        aria-label="起诉状预览"
        className="@container overflow-hidden rounded-xl bg-muted/50 p-2 shadow-sm ring-1 ring-foreground/10 sm:p-6"
      >
        <ComplaintPreview paragraphs={complaint.paragraphs} />
      </section>

      <aside className="flex flex-col gap-4 lg:sticky lg:top-[calc(var(--spacing-header)+1.5rem)]">
        <div className="flex flex-col gap-2 rounded-xl bg-card p-4 shadow-sm ring-1 ring-foreground/10">
          <Button onClick={() => downloadComplaint(complaint)} className="w-full gap-2">
            <Download className="h-4 w-4" />
            下载 Word 文档
          </Button>
          <div className="grid grid-cols-2 gap-2">
            <Button variant="outline" onClick={onBack} className="gap-1.5">
              <ArrowLeft className="h-4 w-4" />
              返回修改
            </Button>
            <Button
              variant="ghost"
              onClick={onNewCase}
              className="gap-1.5 text-muted-foreground hover:text-foreground"
            >
              <FilePlus2 className="h-3.5 w-3.5" />
              开始新案件
            </Button>
          </div>
        </div>

        <PreviewMarksPanel marks={marks} missing={missingNotes(complaint.missingFields)} />
      </aside>
    </div>
  );
}
