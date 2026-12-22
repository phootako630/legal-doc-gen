// 打开分析失败的案件：没有可审核的内容，请律师重新上传材料
import { TriangleAlert, Upload } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Card, CardContent } from '@/components/ui/card';

export function FailedCase({ onReupload }: { onReupload: () => void }) {
  return (
    <Card className="shadow-sm">
      <CardContent className="flex flex-col items-center gap-4 py-12 text-center">
        <TriangleAlert className="h-8 w-8 text-destructive" />
        <h2 className="text-base font-semibold">这个案件没有分析完</h2>
        <p className="max-w-md text-sm leading-relaxed text-muted-foreground">
          分析途中出错或被中断，没有可以审核的内容。请重新上传材料，系统会作为一个新案件重新分析；这个案件到期后自动清除。
        </p>
        <Button onClick={onReupload} className="gap-2">
          <Upload className="h-4 w-4" />
          重新上传材料
        </Button>
      </CardContent>
    </Card>
  );
}
