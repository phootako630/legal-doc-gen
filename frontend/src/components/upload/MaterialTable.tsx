// 选中的文件表：一个文件一行（MaterialRow）。上传前只有文件名和大小，读完后在同一行确认材料类型、拆分。
// 上传页、补充材料页（新增的文件）共用
import type { DocType, ParsedFile } from '@/lib/types';
import { uploadRows } from '@/lib/upload-rows';
import type { UploadSession } from '@/lib/upload-session';
import { MaterialRow } from './MaterialRow';
import { MaterialList } from './MaterialRowParts';

interface MaterialTableProps {
  title: string;
  files: File[];
  session: UploadSession | null;
  /** 这次正在上传的文件 */
  sending: File[];
  /** 已经传过材料：没传的几行写明「还没上传」 */
  uploaded: boolean;
  /** 「合同」不止一份，类型是合同的几行标黄 */
  checkContracts: boolean;
  /** 补充材料时案件里保留的材料：新增的可能和它们重复，提醒律师核对 */
  kept?: ParsedFile[];
  onRemove: (file: File) => void;
  onChangeType: (index: number, type: DocType) => void;
  /** 拆分这份合并文件，或对拆出来的几份重新拆分 */
  onSplit: (material: ParsedFile) => void;
  onUndoSplit: (material: ParsedFile) => void;
}

export function MaterialTable({ title, files, session, sending, ...row }: MaterialTableProps) {
  return (
    <MaterialList
      title={title}
      hint={session ? '类型由系统识别，有误请改正；之后按所选类型读取材料。' : undefined}
    >
      {uploadRows(files, session, sending).map((r, i) => (
        <MaterialRow key={i} row={r} {...row} />
      ))}
    </MaterialList>
  );
}
