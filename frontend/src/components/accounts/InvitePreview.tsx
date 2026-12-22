// 批量邀请生成前的核对表：逐行列出从粘贴内容里认出的姓名和手机号，序号与报错里的「第几位」一致
import type { ParsedPerson } from '@/lib/account-links';

export function InvitePreview({ people }: { people: ParsedPerson[] }) {
  return (
    <div className="max-w-lg space-y-1.5">
      <p className="text-sm font-medium">请核对姓名和手机号，有错在上面改</p>
      <ol className="max-h-72 divide-y divide-border overflow-y-auto rounded-lg border border-border text-sm">
        {people.map((p, i) => (
          <li key={i} className="flex gap-3 px-3 py-2">
            <span className="w-6 shrink-0 text-muted-foreground">{i + 1}</span>
            {p.problem ? (
              <span className="min-w-0 flex-1 break-words">
                {p.display_name}
                <span className="block text-destructive">{p.problem}</span>
              </span>
            ) : (
              <>
                <span className="min-w-0 flex-1 break-words">
                  {p.display_name || <span className="text-destructive">没有姓名</span>}
                </span>
                <span className="w-44 shrink-0">
                  {p.phone || <span className="text-destructive">没有手机号</span>}
                </span>
              </>
            )}
          </li>
        ))}
      </ol>
    </div>
  );
}
