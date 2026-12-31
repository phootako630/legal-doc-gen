// 第四步：预览与下载——左侧 A4 预览起诉状全文（高亮标记着色），右侧吸顶面板：提醒计数、图例、下载 Word、返回与定稿入口
import { Card, CardContent } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Download, ArrowLeft, FilePlus2 } from 'lucide-react';
import { ComplaintPreview } from './ComplaintPreview';
import { FinalDraftEntry } from './FinalDraftEntry';
import { PreviewMarksPanel } from './PreviewMarksPanel';
import { downloadComplaint } from '@/lib/complaint-docx';
import { countComplaintMarks, missingNotes } from '@/lib/complaint-marks';
import type { CaseSummary, GeneratedComplaint } from '@/lib/types';

interface PreviewStepProps {
  complaint: GeneratedComplaint;
  /** 律师在审核页改过的字段，据此写明【待补充】的原因 */
  edits: Record<string, string>;
  onBack: () => void;
  /** 新建案件：当前案件仍在「我的案件」里 */
  onNewCase: () => void;
  /** 这个案件在「我的案件」列表里的一项，据此显示定稿入口；列表还没取到时为空 */
  caseSummary: CaseSummary | undefined;
  /** 定稿交上、撤回后，重新读取列表 */
  onDraftChanged: () => void;
}

export function PreviewStep(props: PreviewStepProps) {
  const { complaint, edits, onBack, onNewCase, caseSummary, onDraftChanged } = props;
  const marks = countComplaintMarks(complaint.text);

  return (
    // 右栏随窗口放宽：留空原因是整句话，320px 一行只有二十来个字；纸张最宽 210mm，宽屏让出来的是两侧灰底
    <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,1fr)_clamp(20rem,30%,28rem)]">
      {/* 灰色托盘衬托 A4 纸张；@container：纸张字号随托盘宽度缩放 */}
      <section
        aria-label="起诉状预览"
        className="@container overflow-hidden rounded-xl bg-muted/50 p-2 ring-1 ring-foreground/10 sm:p-6"
      >
        <ComplaintPreview paragraphs={complaint.paragraphs} />
      </section>

      <aside className="flex flex-col gap-6 lg:sticky lg:top-[calc(var(--spacing-header)+1.5rem)]">
        <Card>
          <CardContent className="flex flex-col gap-4">
            <div className="flex flex-col gap-2">
              <Button onClick={() => downloadComplaint(complaint)} className="w-full">
                <Download />
                下载 Word 文档
              </Button>
              <div className="grid grid-cols-2 gap-2">
                <Button variant="outline" onClick={onBack}>
                  <ArrowLeft />
                  返回修改
                </Button>
                <Button
                  variant="ghost"
                  onClick={onNewCase}
                  className="text-muted-foreground hover:text-foreground"
                >
                  <FilePlus2 />
                  新建案件
                </Button>
              </div>
            </div>
            {caseSummary?.final_draft && (
              <FinalDraftEntry caseSummary={caseSummary} onChanged={onDraftChanged} />
            )}
          </CardContent>
        </Card>

        <PreviewMarksPanel marks={marks} missing={missingNotes(complaint.missingFields, edits)} />
      </aside>
    </div>
  );
}
