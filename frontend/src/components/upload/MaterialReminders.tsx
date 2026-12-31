// 按当前选的类型提醒：有几份合同要核对、哪类材料系统不读、缺哪些材料。上传页、补充材料页共用
import { TriangleAlert } from 'lucide-react';
import { Notice } from '@/components/layout/Notice';
import { canSplit, maybeMerged } from '@/lib/material-split';
import {
  contractsToCheck,
  docTypeLabel,
  materialCount,
  materialStatus,
  UNREAD_TYPE,
} from '@/lib/materials';
import type { ParsedFile } from '@/lib/types';

/** materials：分析要用的全部材料；补充材料时是保留的加上新增的 */
export function MaterialReminders({ materials }: { materials: ParsedFile[] }) {
  const status = materialStatus(materials);
  const contracts = contractsToCheck(materials);
  const unread = materialCount(materials, UNREAD_TYPE);
  const unreadMerged = materials.filter((m) => m.identified_type === UNREAD_TYPE && maybeMerged(m));
  // 能拆的直接拆；案件里已有的浏览器里没有文件，要重新上传；单页、Word、拆出来的不用拆
  let splitText = '。';
  if (unreadMerged.some(canSplit)) splitText = '或先拆分。';
  else if (unreadMerged.length > 0) splitText = '；几份材料合在一份 PDF 里的，请去掉后重新上传再拆分。';

  return (
    <div className="flex flex-col gap-2 empty:hidden">
      {contracts > 0 && (
        <Notice dense role="status" icon={null} className="text-xs">
          有 {contracts} 份材料的类型是「合同」，请核对类型是否正确。买卖合同和安装合同各有一份是正常的。
        </Notice>
      )}

      {unread > 0 && (
        <Notice dense role="status" icon={null} className="text-xs">
          有 {unread} 份材料的类型是「{docTypeLabel(UNREAD_TYPE)}
          」，系统没有读这些材料，签证、报价、结算金额请自行核对。如果里面有合同等其他材料，请改正类型
          {splitText}
        </Notice>
      )}

      {status.missing.length > 0 && (
        <p
          className={`flex items-start gap-1.5 text-xs ${
            status.canProceed ? 'text-muted-foreground' : 'text-status-conflict'
          }`}
        >
          <TriangleAlert className="mt-0.5 h-3.5 w-3.5 shrink-0" />
          <span>
            按当前选择，缺少{status.missing.join('、')}
            {status.canProceed ? '（验收报告缺失不影响开始分析）' : '，建议补充后再分析'}。
            {materials.some(canSplit) && '如果它们合并在上面某一份 PDF 里，请点该文件的「拆分」；'}
            漏传的材料可直接在上方添加，已上传的不用重传。
          </span>
        </p>
      )}
    </div>
  );
}
