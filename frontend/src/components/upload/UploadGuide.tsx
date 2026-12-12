// 上传页右侧的材料清单：列出系统认得的材料类型及是否必需，律师上传前对照准备
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { DOC_TYPE_OPTIONS, materialRequirement, type MaterialRequirement } from '@/lib/materials';
import { cn } from '@/lib/utils';

const TONE: Record<MaterialRequirement, string> = {
  必需: 'border-primary/30 bg-primary/8 text-primary',
  建议: 'border-status-review-border bg-status-review-bg text-status-review',
  如有: 'border-border bg-muted text-muted-foreground',
};

export function UploadGuide() {
  const options = DOC_TYPE_OPTIONS.filter((o) => o.value !== '未知');
  return (
    <Card className="shadow-sm">
      <CardHeader className="border-b border-border pb-3">
        <CardTitle className="text-sm font-semibold">材料清单</CardTitle>
      </CardHeader>
      <CardContent className="pt-0">
        <ul className="flex flex-col divide-y divide-border">
          {options.map((o) => {
            const req = materialRequirement(o.value);
            return (
              <li key={o.value} className="flex items-start justify-between gap-3 py-2.5">
                <div className="min-w-0">
                  <p className="text-sm font-medium">{o.label}</p>
                  <p className="text-xs text-muted-foreground">{o.hint}</p>
                </div>
                <span
                  className={cn(
                    'mt-0.5 shrink-0 rounded border px-1.5 py-0.5 text-[11px] font-medium',
                    TONE[req],
                  )}
                >
                  {req}
                </span>
              </li>
            );
          })}
        </ul>
        <p className="mt-3 text-xs leading-relaxed text-muted-foreground">
          验收报告缺失不影响开始分析；扫描件会先识别文字，耗时稍长。
        </p>
      </CardContent>
    </Card>
  );
}
