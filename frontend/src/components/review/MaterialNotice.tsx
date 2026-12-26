// 材料页上方的提示层：notice 是要律师留意的提示（#254 原文未找到的待核实字段：这一页没找到这个值、请核对；
// 派生字段跳到出处页：值是按规则推出的，不一定在这一页原样出现）；
// notes 是帮律师看懂面板的说明（#256：律师修改后「已修改为 ××」，画框说明——同页多处、原文写法不同、没找到坐标、
// 扫描页）。只叠在内容上方，不碰页面渲染与画框；PDF 页与 Word 文字都套这一层，加载中、加载失败时也套（#469）。
// 有没有提示都是同一层结构：律师改值时「已修改为 ××」从无到有，里面的内容不能因此重新挂载，否则正在看的来源、页码、
// 缩放都会丢，材料还要重新下载（#473）。
import type { ReactNode } from 'react';
import { Info } from 'lucide-react';

interface MaterialNoticeProps {
  notice?: string;
  notes?: readonly string[];
  children: ReactNode;
}

export default function MaterialNotice({ notice, notes, children }: MaterialNoticeProps) {
  return (
    <div className="flex h-full min-h-0 flex-col gap-2">
      {notes?.map((note) => (
        <p
          key={note}
          role="note"
          className="rounded-md border bg-muted/40 px-3 py-1.5 text-xs text-foreground"
        >
          {note}
        </p>
      ))}
      {notice && (
        <p
          role="note"
          className="flex items-center gap-2 rounded-md border border-status-review-border bg-status-review-bg px-3 py-2 text-sm text-status-review"
        >
          <Info className="h-4 w-4 shrink-0" />
          {notice}
        </p>
      )}
      <div className="min-h-0 flex-1">{children}</div>
    </div>
  );
}
