// 正在输入、还没确认的内容：保存、生成、离开案件、切到登录页之前先收下，免得随页面一起消失

/**
 * 编辑框关上时要存的内容，没改过为 null。与打开编辑框时的值比，不与当前值比：编辑期间系统可能已重新推出这一项
 * （#422），律师没动过的旧值不能当成修改存下来
 */
export function changedDraft(opened: string, draft: string): string | null {
  return draft === opened ? null : draft;
}

/** 字段编辑框失去焦点即确认，会同步交给自动保存 */
export function commitDraft(): void {
  if (document.activeElement instanceof HTMLTextAreaElement) document.activeElement.blur();
}
