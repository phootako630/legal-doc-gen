// 原告信息表内容：名称 / 信用代码 / 法定代表人或负责人 / 住所地
import { DataTable } from '@/components/layout/DataTable';
import { TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import type { BranchEntry } from '@/lib/types';

export function BranchList({ entries }: { entries: BranchEntry[] }) {
  return (
    <DataTable className="min-w-180 table-fixed">
      {/* 列宽按内容定：信用代码 18 位不换行，给固定宽度；「法定代表人 / 负责人」表头较长，给足宽度并允许换行，免得压到「住所地」 */}
      <TableHeader>
        <TableRow>
          <TableHead className="w-[28%]">原告名称</TableHead>
          <TableHead className="w-48">统一社会信用代码</TableHead>
          <TableHead className="w-[18%] whitespace-normal">
            法定代表人 / 负责人
          </TableHead>
          <TableHead>住所地</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {entries.map((e) => (
          <TableRow key={e.name}>
            <TableCell className="whitespace-normal font-medium">{e.name}</TableCell>
            <TableCell className="tabular-nums">{e.credit_code}</TableCell>
            <TableCell>{e.representative}</TableCell>
            <TableCell className="whitespace-normal text-muted-foreground">{e.address}</TableCell>
          </TableRow>
        ))}
      </TableBody>
    </DataTable>
  );
}
