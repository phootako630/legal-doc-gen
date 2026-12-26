// 邀请律师的表单：逐个填写，或一次粘贴多人；生成成功后清空
import { useState } from 'react';
import { Info, Link2, Loader2 } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import { Textarea } from '@/components/ui/textarea';
import { invitablePeople, parsePeople, tooManyPeople, type Person } from '@/lib/account-links';
import { InvitePreview } from './InvitePreview';

interface InviteFormProps {
  busy: boolean;
  /** 返回是否全部生成成功；失败时填写内容保留，原因由账号管理页显示：
      平时在页面底部，账号列表一次都没读到时在「账号」卡片里 */
  onSubmit: (people: Person[]) => Promise<boolean>;
}

export function InviteForm({ busy, onSubmit }: InviteFormProps) {
  const [name, setName] = useState('');
  const [phone, setPhone] = useState('');
  const [pasted, setPasted] = useState('');
  // busy 在刷新、停用等其他操作时也为真：转圈只表示正在生成邀请，不能跟着 busy 走
  const [submitting, setSubmitting] = useState(false);
  const parsed = parsePeople(pasted);
  const people = invitablePeople(parsed);
  const tooMany = tooManyPeople(parsed);

  const submit = async (list: Person[]) => {
    setSubmitting(true);
    const ok = await onSubmit(list);
    setSubmitting(false);
    return ok;
  };
  const submitOne = async (e: React.FormEvent) => {
    e.preventDefault();
    if (await submit([{ display_name: name, phone }])) {
      setName('');
      setPhone('');
    }
  };
  const submitMany = async (e: React.FormEvent) => {
    e.preventDefault();
    if (people && (await submit(people))) setPasted('');
  };

  const icon = submitting ? (
    <Loader2 className="h-4 w-4 animate-spin" />
  ) : (
    <Link2 className="h-4 w-4" />
  );

  return (
    <div className="space-y-4">
      <p className="flex items-start gap-2 rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-900">
        <Info className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
        已经有账号的律师不要再发邀请，否则一人两个账号，案件分散在两处；请在下面的「账号」里点「改资料」补上手机号。
      </p>
      <Tabs defaultValue="one">
        <TabsList>
          <TabsTrigger value="one" className="px-3">
            填一位
          </TabsTrigger>
          <TabsTrigger value="many" className="px-3">
            粘贴多位
          </TabsTrigger>
        </TabsList>
        <TabsContent value="one" className="pt-2">
          <form onSubmit={submitOne} className="flex flex-wrap items-end gap-3">
            <label className="w-44 space-y-1.5">
              <span className="block text-sm font-medium">姓名</span>
              <Input value={name} onChange={(e) => setName(e.target.value)} autoComplete="off" />
            </label>
            <label className="w-52 space-y-1.5">
              <span className="block text-sm font-medium">手机号</span>
              <Input
                value={phone}
                onChange={(e) => setPhone(e.target.value)}
                inputMode="tel"
                autoComplete="off"
              />
            </label>
            <Button type="submit" disabled={busy || !name.trim() || !phone.trim()}>
              {icon}
              生成邀请链接
            </Button>
          </form>
        </TabsContent>
        <TabsContent value="many" className="pt-2">
          <form onSubmit={submitMany} className="space-y-3">
            <label className="block space-y-1.5">
              <span className="block text-sm font-medium">每行一位：姓名 手机号</span>
              <Textarea
                value={pasted}
                onChange={(e) => setPasted(e.target.value)}
                placeholder={'张三 13800000000\n李四 13800000001'}
                className="max-h-72 min-h-28 max-w-lg"
              />
            </label>
            {parsed.length > 0 && <InvitePreview people={parsed} />}
            {tooMany && (
              <p role="alert" className="text-sm text-destructive">
                {tooMany}
              </p>
            )}
            <Button type="submit" disabled={busy || !people}>
              {icon}
              {parsed.length > 0 ? `生成 ${parsed.length} 条邀请链接` : '生成邀请链接'}
            </Button>
          </form>
        </TabsContent>
      </Tabs>
    </div>
  );
}
