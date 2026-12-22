// 复制文字到剪贴板：优先用浏览器剪贴板接口；http 访问（内网验证）时没有该接口，退回选中文字再复制
export async function copyText(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    return copyBySelection(text);
  }
}

function copyBySelection(text: string): boolean {
  const el = document.createElement('textarea');
  el.value = text;
  el.style.position = 'fixed';
  el.style.opacity = '0';
  // 放在当前焦点旁边而不是 body：弹窗会把焦点锁在弹窗内，放外面选不中
  (document.activeElement?.parentElement ?? document.body).appendChild(el);
  el.select();
  try {
    return document.execCommand('copy');
  } catch {
    return false;
  } finally {
    el.remove();
  }
}
