// 正在输入、还没确认的内容：保存、生成、离开案件、切到登录页之前先收下，免得随页面一起消失

/** 字段编辑框失去焦点即确认，会同步交给自动保存 */
export function commitDraft(): void {
  if (document.activeElement instanceof HTMLTextAreaElement) document.activeElement.blur();
}
