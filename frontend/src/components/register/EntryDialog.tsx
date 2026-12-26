// 新增、编辑、补登一条登记的弹窗。新增时可以粘贴附件文件名，拆出合同编号和被告名称，管理员核对后保存
import { useState } from 'react';
import { Loader2, TriangleAlert } from 'lucide-react';
import { Button } from '@/components/ui/button';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { Textarea } from '@/components/ui/textarea';
import { fillFromAttachment, type AttachmentName } from '@/lib/attachment-name';
import type { EntryValues, Lawyer, RegisterEntry } from '@/lib/register';
import { isDuplicate } from '@/lib/register-api';
import { messageOf } from '@/lib/request';
import { fillingHint } from '@/lib/same-defendant';
import { AssigneeSelect } from './AssigneeSelect';
import { DatePicker } from './DatePicker';

interface EntryDialogProps {
  title: string;
  description: string;
  initial: EntryValues;
  /** 可以选的指派律师 */
  lawyers: Lawyer[];
  /** 新增时显示「粘贴附件文件名」 */
  canPaste?: boolean;
  /** 这个被告已有的、没完成的登记；编辑时不含正在改的这条 */
  unfinishedOf: (defendant: string) => RegisterEntry[];
  today: string;
  /** 失败时抛出中文错误；allowDuplicate 为管理员确认过合同编号重复 */
  onSave: (values: EntryValues, allowDuplicate: boolean) => Promise<void>;
  onClose: () => void;
}

const NOTHING: AttachmentName = { contract_no: '', defendant: '' };

/** filled 是从文件名填进去的内容；没填的，可能没认出，也可能管理员自己填过 */
function pasteHint(name: string, filled: AttachmentName): string | null {
  if (!name.trim()) return null;
  if (filled.contract_no && filled.defendant) return '已填入合同编号和被告名称，请核对。';
  if (filled.contract_no) return '只填入了合同编号，请核对；被告名称请自己填或核对。';
  if (filled.defendant) return '只填入了被告名称，请核对；合同编号请自己填或核对。';
  return '没有从文件名填入内容，合同编号和被告名称请自己填或核对。';
}

export function EntryDialog(props: EntryDialogProps) {
  const { title, description, initial, lawyers, canPaste, unfinishedOf, today, onSave, onClose } =
    props;
  const [values, setValues] = useState(initial);
  const [pasted, setPasted] = useState('');
  const [filled, setFilled] = useState(NOTHING);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [duplicate, setDuplicate] = useState(false);

  const set = (change: Partial<EntryValues>) => {
    setValues((v) => ({ ...v, ...change }));
    // 改了编号就重新检查是否登记过
    if (change.contract_no !== undefined) setDuplicate(false);
  };
  const paste = (name: string) => {
    const next = fillFromAttachment(values, filled, name);
    setPasted(name);
    setFilled(next.filled);
    set(next.values);
  };

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setError(null);
    try {
      await onSave(values, duplicate);
      onClose();
    } catch (err) {
      setDuplicate(isDuplicate(err));
      setError(messageOf(err));
      setSaving(false);
    }
  };

  const hint = pasteHint(pasted, filled);
  const sameDefendantHint = fillingHint(unfinishedOf(values.defendant));
  const ready = values.defendant.trim() && values.contract_no.trim() && values.received_on;
  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
          <DialogDescription>{description}</DialogDescription>
        </DialogHeader>
        <form onSubmit={submit} className="space-y-3">
          {canPaste && (
            <label className="block space-y-1.5 rounded-lg bg-muted/50 p-3">
              <span className="text-sm font-medium">粘贴附件文件名（可以不填）</span>
              <Input
                value={pasted}
                onChange={(e) => paste(e.target.value)}
                placeholder="如 AH9000001南京虚构置业有限公司诉讼审批表.pdf"
                className="h-9 bg-background"
              />
              {hint && <span className="block text-xs text-muted-foreground">{hint}</span>}
            </label>
          )}
          <label className="block space-y-1.5">
            <span className="text-sm font-medium">被告名称</span>
            <Input
              value={values.defendant}
              onChange={(e) => set({ defendant: e.target.value })}
              className="h-9"
            />
          </label>
          {/* 一直在页面上，内容变了读屏才会念 */}
          <p
            role="status"
            className={sameDefendantHint ? 'text-xs text-status-review' : 'sr-only'}
          >
            {sameDefendantHint}
          </p>
          <div className="grid gap-3 sm:grid-cols-2">
            <label className="block space-y-1.5">
              <span className="text-sm font-medium">合同编号</span>
              <Input
                value={values.contract_no}
                onChange={(e) => set({ contract_no: e.target.value })}
                className="h-9"
              />
            </label>
            <div className="space-y-1.5">
              <span id="received-on" className="text-sm font-medium">收到邮件日期</span>
              <DatePicker
                labelledBy="received-on"
                value={values.received_on}
                today={today}
                onChange={(received_on) => set({ received_on })}
              />
            </div>
          </div>
          <div className="space-y-1.5">
            <span className="block text-sm font-medium">指派律师（可以不选）</span>
            <AssigneeSelect
              label="指派律师"
              value={values.assignee ?? ''}
              lawyers={lawyers}
              others={[{ value: '', label: '不指派' }]}
              onChange={(username) => set({ assignee: username || null })}
              className="h-9 w-full"
            />
            <p className="text-xs text-muted-foreground">
              选了以后，这位律师在「我的案件」里能看到这条登记，看不到备注。
            </p>
          </div>
          <label className="block space-y-1.5">
            <span className="text-sm font-medium">备注（可以不填）</span>
            <Textarea value={values.note} onChange={(e) => set({ note: e.target.value })} />
          </label>
          {error && (
            <p role="alert" className="flex items-start gap-1.5 text-sm text-destructive">
              <TriangleAlert className="mt-0.5 h-4 w-4 shrink-0" />
              {error}
              {duplicate && '。如果是同一合同再次要求起诉，可以仍然保存。'}
            </p>
          )}
          <DialogFooter>
            <Button type="button" variant="outline" onClick={onClose} disabled={saving}>
              取消
            </Button>
            <Button type="submit" disabled={saving || !ready} className="gap-2">
              {saving && <Loader2 className="h-4 w-4 animate-spin" />}
              {duplicate ? '仍然保存' : '保存'}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
