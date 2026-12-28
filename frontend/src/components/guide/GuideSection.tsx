// 使用说明的版式：一节一行，宽屏时标题在左、内容在右；步骤、要点和表格的样式都在这里定，各部分只管文字
import { DataRow, DataTable } from '@/components/layout/DataTable';
import { TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';

export function GuideSection({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="grid gap-x-8 gap-y-3 px-6 py-6 lg:grid-cols-[11rem_minmax(0,1fr)]">
      <h2 className="text-base font-semibold">{title}</h2>
      <div className="flex max-w-3xl flex-col gap-4 text-sm">{children}</div>
    </section>
  );
}

export function GuideSteps({ children }: { children: React.ReactNode }) {
  return <ol className="flex list-decimal flex-col gap-2 pl-5">{children}</ol>;
}

export function GuideList({ children }: { children: React.ReactNode }) {
  return <ul className="flex list-disc flex-col gap-2 pl-5">{children}</ul>;
}

interface GuideTableProps {
  head: [string, string, string];
  rows: { key: string; cells: [React.ReactNode, string, string] }[];
}

export function GuideTable({ head, rows }: GuideTableProps) {
  return (
    <DataTable>
      <TableHeader>
        <TableRow>
          {head.map((h) => (
            <TableHead key={h}>{h}</TableHead>
          ))}
        </TableRow>
      </TableHeader>
      <TableBody>
        {rows.map(({ key, cells: [name, meaning, action] }) => (
          <DataRow key={key}>
            <TableCell className="align-top font-medium whitespace-normal">{name}</TableCell>
            <TableCell className="align-top whitespace-normal">{meaning}</TableCell>
            <TableCell className="align-top whitespace-normal">{action}</TableCell>
          </DataRow>
        ))}
      </TableBody>
    </DataTable>
  );
}
