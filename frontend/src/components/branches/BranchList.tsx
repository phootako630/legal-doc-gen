// 原告信息表内容：名称 / 信用代码 / 法定代表人或负责人 / 住所地
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table';
import type { BranchEntry } from '@/lib/types';

export function BranchList({ entries }: { entries: BranchEntry[] }) {
  return (
    <Table className="table-fixed">
      {/* 列宽按内容定：「法定代表人 / 负责人」表头较长，给足宽度并允许换行，免得压到「住所地」 */}
      <TableHeader className="bg-muted/60">
        <TableRow>
          <TableHead className="w-[28%] text-xs font-semibold text-muted-foreground">原告名称</TableHead>
          <TableHead className="w-[22%] text-xs font-semibold text-muted-foreground">统一社会信用代码</TableHead>
          <TableHead className="w-[18%] whitespace-normal text-xs font-semibold text-muted-foreground">
            法定代表人 / 负责人
          </TableHead>
          <TableHead className="text-xs font-semibold text-muted-foreground">住所地</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {entries.map((e) => (
          <TableRow key={e.name}>
            <TableCell className="whitespace-normal font-medium">{e.name}</TableCell>
            <TableCell className="font-mono text-xs">{e.credit_code}</TableCell>
            <TableCell>{e.representative}</TableCell>
            <TableCell className="whitespace-normal text-muted-foreground">{e.address}</TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}
