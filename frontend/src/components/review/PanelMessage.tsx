// 材料面板只显示一句提示时的内容（没有定位、派生字段、还没选中字段等），居中显示。
export default function PanelMessage({ message }: { message: string }) {
  return (
    <div className="flex h-full min-h-40 items-center justify-center px-4 text-center text-sm
      text-muted-foreground">
      {message}
    </div>
  );
}
