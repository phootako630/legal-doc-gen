// 批量登记的弹窗：一次选多个审批表附件，按文件名列出各条，统一填收到日期、勾选几条一起指派律师，核对后一次保存
import { useRef, useState } from 'react';
import { Loader2 } from 'lucide-react';
import { Notice } from '@/components/layout/Notice';
import { Button } from '@/components/ui/button';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import type { Lawyer, RegisterEntry } from '@/lib/register';
import {
  addBlank,
  addFiles,
  assignChecked,
  BATCH_MAX,
  batchItems,
  changeDay,
  changeRow,
  rowIssues,
  sameDefendantHints,
  type BatchItem,
  type BatchRow,
} from '@/lib/register-batch';
import { messageOf } from '@/lib/request';
import { cn } from '@/lib/utils';
import { BatchRows } from './BatchRows';
import { BatchTools } from './BatchTools';

interface BatchDialogProps {
  /** 已有的登记，用来看合同编号登记过没有 */
  entries: RegisterEntry[];
  lawyers: Lawyer[];
  /** 这个被告已有的、没完成的登记 */
  unfinishedOf: (defendant: string) => RegisterEntry[];
  today: string;
  /** 失败时抛出中文错误，一条都没有保存 */
  onSave: (items: BatchItem[]) => Promise<void>;
  onClose: () => void;
}

export function BatchDialog(props: BatchDialogProps) {
  const { entries, lawyers, unfinishedOf, today, onSave, onClose } = props;
  const [rows, setRows] = useState<BatchRow[]>([]);
  const [day, setDay] = useState(today);
  const [hint, setHint] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [leaving, setLeaving] = useState(false);
  const [dragging, setDragging] = useState(false);
  const input = useRef<HTMLInputElement>(null);

  // 改过以后，上一次保存失败的原因（里面写着第几条）不一定还对。hint 说的是上次选的文件，留到下次选文件再换
  const update = (next: BatchRow[]) => {
    setRows(next);
    setError(null);
  };
  const addAll = (files: File[]) => {
    if (saving || !files.length) return;
    const added = addFiles(rows, files, day);
    update(added.rows);
    setHint(added.hint);
  };
  const close = () => {
    if (saving) return;
    if (rows.length) setLeaving(true);
    else onClose();
  };
  const submit = async () => {
    setSaving(true);
    setError(null);
    try {
      await onSave(batchItems(rows, entries));
      onClose();
    } catch (err) {
      setError(messageOf(err));
      setSaving(false);
    }
  };

  const issues = rowIssues(rows, entries, lawyers);
  const blocked = issues.filter((i) => i.blocked).length;
  const pick = () => input.current?.click();
  return (
    <Dialog open onOpenChange={(open) => !open && close()}>
      <DialogContent
        showCloseButton={false}
        className="max-h-[calc(100dvh-2rem)] overflow-y-auto sm:max-w-[min(72rem,calc(100%-2rem))]"
        onDragOver={(e) => {
          e.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDragging(false);
          addAll([...e.dataTransfer.files]);
        }}
      >
        <DialogHeader>
          <DialogTitle>批量登记</DialogTitle>
          <DialogDescription>
            选中邮件里的审批表附件，系统按文件名填好合同编号和被告名称，请逐条核对。只读取文件名，文件不会上传。
          </DialogDescription>
        </DialogHeader>
        <input
          ref={input}
          type="file"
          multiple
          aria-label="选择审批表附件"
          className="hidden"
          onChange={(e) => {
            addAll([...(e.target.files ?? [])]);
            e.target.value = '';
          }}
        />
        <div
          className={cn(
            'flex flex-wrap items-center justify-center gap-2 rounded-lg border border-dashed p-4',
            dragging ? 'border-primary bg-primary/5' : 'border-border',
            !rows.length && 'py-6',
          )}
        >
          <Button type="button" variant="outline" disabled={saving} onClick={pick}>
            {rows.length ? '继续选择附件' : '选择附件（可以多选）'}
          </Button>
          <span className="text-muted-foreground">也可以把文件拖到这里</span>
          <Button
            type="button"
            variant="ghost"
            disabled={saving || rows.length >= BATCH_MAX}
            onClick={() => update(addBlank(rows, day))}
          >
            手工加一条
          </Button>
        </div>
        {/* 一直在页面上，内容变了读屏才会念；没有提示时不占间距 */}
        <div role="status" className={hint ? undefined : 'sr-only'}>
          {hint && <Notice dense role="note">{hint}</Notice>}
        </div>

        {rows.length > 0 && (
          // 保存时整块不能再改：提交的是点保存那一刻的内容
          <fieldset disabled={saving} className="min-w-0 space-y-4">
            <BatchTools
              day={day}
              today={today}
              lawyers={lawyers}
              checked={rows.filter((r) => r.checked).length}
              onDay={(next) => {
                update(changeDay(rows, next));
                setDay(next);
              }}
              onAssign={(assignee) => update(assignChecked(rows, assignee))}
            />
            {/* 减去弹窗里其余部分的高度：矮屏上底部的按钮也看得到 */}
            <div className="max-h-[calc(100dvh-28rem)] min-h-40 overflow-y-auto">
              <BatchRows
                rows={rows}
                issues={issues}
                sameDefendant={sameDefendantHints(rows, unfinishedOf)}
                lawyers={lawyers}
                today={today}
                onChange={(key, change) => update(changeRow(rows, key, change))}
                onCheckAll={(all) => setRows(rows.map((r) => ({ ...r, checked: all })))}
                onRemove={(key) => update(rows.filter((r) => r.key !== key))}
              />
            </div>
          </fieldset>
        )}
        {error && <Notice dense tone="error">{error}</Notice>}
        <DialogFooter className="sm:items-center">
          {leaving ? (
            <>
              <p role="alert">关闭后，列表里的 {rows.length} 条不会保存。</p>
              <Button type="button" variant="outline" autoFocus onClick={() => setLeaving(false)}>
                继续填写
              </Button>
              <Button type="button" variant="destructive" onClick={onClose}>
                不保存，关闭
              </Button>
            </>
          ) : (
            <>
              {blocked > 0 && (
                <span className="text-destructive">还有 {blocked} 条没填完或要确认</span>
              )}
              <Button type="button" variant="outline" onClick={close} disabled={saving}>
                取消
              </Button>
              <Button
                type="button"
                disabled={saving || !rows.length || blocked > 0}
                onClick={() => void submit()}
              >
                {saving && <Loader2 className="animate-spin" />}
                {rows.length ? `登记 ${rows.length} 条` : '登记'}
              </Button>
            </>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
