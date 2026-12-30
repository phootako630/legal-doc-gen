// 上传页的文件表：一个文件一行（MaterialRow）。上传前只有文件名和大小，读完后在同一行确认材料类型、拆分，
// 并按当前选择提示缺哪些材料、有几份合同要核对、哪类材料系统不读
import { TriangleAlert } from 'lucide-react';
import { Notice } from '@/components/layout/Notice';
import { canSplit } from '@/lib/material-split';
import {
  contractsToCheck,
  docTypeLabel,
  materialCount,
  materialStatus,
  UNREAD_TYPE,
} from '@/lib/materials';
import type { DocType, ParsedFile } from '@/lib/types';
import { uploadRows } from '@/lib/upload-rows';
import type { UploadSession } from '@/lib/upload-session';
import { MaterialRow } from './MaterialRow';

interface MaterialTableProps {
  files: File[];
  session: UploadSession | null;
  /** 这次正在上传的文件 */
  sending: File[];
  onRemove: (file: File) => void;
  onChangeType: (index: number, type: DocType) => void;
  /** 拆分这份合并文件，或对拆出来的几份重新拆分 */
  onSplit: (material: ParsedFile) => void;
  onUndoSplit: (material: ParsedFile) => void;
}

export function MaterialTable({ files, session, sending, ...actions }: MaterialTableProps) {
  const materials = session?.result.files ?? [];
  const status = session ? materialStatus(materials) : null;
  const contracts = contractsToCheck(materials);
  const unread = materialCount(materials, UNREAD_TYPE);

  return (
    <div className="flex flex-col gap-2">
      {/* 上传前后都占一行，读完时表格不往下跳 */}
      <p className="text-sm font-medium">
        {session ? '请确认每份材料的类型' : '已选文件'}
        {session && (
          <span className="ml-2 text-xs font-normal text-muted-foreground">
            类型由系统识别，有误请改正；之后按所选类型读取材料。
          </span>
        )}
      </p>

      <ul className="divide-y divide-border overflow-hidden rounded-lg border border-border">
        {uploadRows(files, session, sending).map((row, i) => (
          <MaterialRow
            key={i}
            row={row}
            uploaded={session !== null}
            checkContracts={contracts > 0}
            {...actions}
          />
        ))}
      </ul>

      {contracts > 0 && (
        <Notice dense role="status" icon={null} className="text-xs">
          有 {contracts} 份材料的类型是「合同」，请核对类型是否正确。买卖合同和安装合同各有一份是正常的。
        </Notice>
      )}

      {unread > 0 && (
        <Notice dense role="status" icon={null} className="text-xs">
          有 {unread} 份材料的类型是「{docTypeLabel(UNREAD_TYPE)}
          」，系统没有读这些材料，签证、报价、结算金额请自行核对。如果里面有合同等其他材料，请改正类型或先拆分。
        </Notice>
      )}

      {status && status.missing.length > 0 && (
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
