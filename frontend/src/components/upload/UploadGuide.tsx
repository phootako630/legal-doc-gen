// 上传页、补充材料页右侧的材料清单：列出系统要读的材料类型及是否必需，律师上传前对照准备；识别后写明每类已有几份
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import {
  DOC_TYPE_OPTIONS,
  materialCount,
  materialRequirement,
  UNREAD_TYPE,
} from '@/lib/materials';
import type { DocType, ParsedFile } from '@/lib/types';
import { cn } from '@/lib/utils';

/** 一类材料要不要传；识别后没有的加写「未上传」，已有的只写份数 */
function Mark({ type, materials }: { type: DocType; materials: ParsedFile[] | null }) {
  const count = materialCount(materials ?? [], type);
  if (count > 0) return <p>已有 {count} 份</p>;
  const requirement = materialRequirement(type);
  return (
    <div className={cn(requirement === '必需' ? 'font-semibold' : 'text-muted-foreground')}>
      {materials && <p>未上传</p>}
      <p>{requirement}</p>
    </div>
  );
}

interface UploadGuideProps {
  /** 已识别的材料，类型按律师当前的选择；还没上传识别时为 null */
  materials: ParsedFile[] | null;
}

export function UploadGuide({ materials }: UploadGuideProps) {
  const options = DOC_TYPE_OPTIONS.filter((o) => o.value !== '未知' && o.value !== UNREAD_TYPE);
  return (
    <Card>
      <CardHeader>
        <CardTitle>材料清单</CardTitle>
      </CardHeader>
      <CardContent>
        <ul className="flex flex-col divide-y divide-border">
          {options.map((o) => (
            <li key={o.value} className="flex items-start justify-between gap-3 py-2 first:pt-0">
              <div className="min-w-0">
                <p className="text-sm font-medium">{o.label}</p>
                <p className="text-xs text-muted-foreground">{o.hint}</p>
                {o.value === '验收报告' && (
                  <p className="text-xs text-muted-foreground">没有也可以开始分析</p>
                )}
              </div>
              <div className="mt-0.5 shrink-0 text-right text-xs">
                <Mark type={o.value} materials={materials} />
              </div>
            </li>
          ))}
        </ul>
      </CardContent>
    </Card>
  );
}
