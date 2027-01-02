// 使用说明不过时：写到的期限与后端配置一致，「」里引用的按钮、标签在所指的界面上确实有
import { readdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';
import * as limits from './guide-limits';
import { OVERDUE_DAYS, REGISTER_RETENTION_DAYS } from './register';

const SRC = join(__dirname, '..');
const GUIDE = join(SRC, 'components', 'guide');
const BACKEND = join(SRC, '..', '..', 'backend', 'app');
const backend = ['config.py', 'services/register_match.py']
  .map((file) => readFileSync(join(BACKEND, file), 'utf8'))
  .join('\n');

/** 后端常量的默认值：直接写的数字，或 int(os.getenv("名称", "数字"))；写成算式等认不出的为 NaN */
function backendDefault(name: string): number {
  const value = `(?:int\\(os\\.getenv\\("${name}", "(\\d+)"\\)\\)|(\\d+))`;
  const m = backend.match(new RegExp(`^${name} = ${value}[ \\t]*(?:#.*)?$`, 'm'));
  return Number(m?.[1] ?? m?.[2]);
}

/** 说明里「」引用的名称 → 它在界面上的文件。说明新引用一个名称，在这里加一行 */
const QUOTED: Record<string, string> = {
  正常: 'review/FieldStatusBadge.tsx',
  冲突: 'review/FieldStatusBadge.tsx',
  待核实: 'review/FieldStatusBadge.tsx',
  反馈问题: 'review/FieldRow.tsx',
  拆分: 'upload/MaterialRow.tsx',
  补充材料: 'review/ReviewActionBar.tsx',
  重新分析: 'upload/SupplementStep.tsx',
  改用新值: 'review/NewValue.tsx',
  改选: 'review/CaseContract.tsx',
  我的案件: 'layout/AppSidebar.tsx',
  意见反馈: 'layout/GeneralFeedbackDialog.tsx',
  已收到: 'cases/AssignedEntries.tsx',
  改资料: 'accounts/AccountTable.tsx',
  重设密码: 'accounts/AccountTable.tsx',
  停用账号: 'accounts/AccountTable.tsx',
  '更新原告信息表（Excel）': 'branches/BranchAdminPanel.tsx',
  确认更新: 'branches/BranchImportPreview.tsx',
  历史版本: 'branches/BranchHistory.tsx',
  批量登记: 'register/RegisterToolbar.tsx',
  新增登记: 'register/RegisterToolbar.tsx',
  '导入 Excel': 'register/RegisterToolbar.tsx',
  补登记: 'register/UnregisteredCases.tsx',
  关联已有登记: 'register/UnregisteredCases.tsx',
  是同一件: 'register/CheckDialog.tsx',
  不是同一件: 'register/CheckDialog.tsx',
};

/** 去掉注释：注释里提到的不算界面上有 */
const code = (file: string) =>
  readFileSync(file, 'utf8')
    .replace(/\/\*[\s\S]*?\*\//g, '')
    .replace(/^\s*\/\/.*$/gm, '');

/** 界面上有一处文字正好是它：引号里的整个字符串，或标签之间的全部文字；只是句子的一部分不算 */
const shows = (file: string, name: string) =>
  code(join(SRC, 'components', file))
    .split(/['"`<>{}]/)
    .some((text) => text.trim() === name);

describe('使用说明', () => {
  it.each(Object.entries({ ...limits, OVERDUE_DAYS, REGISTER_RETENTION_DAYS }))(
    '%s 与后端配置一致',
    (name, value) => {
      expect(value).toBe(backendDefault(name));
    },
  );

  it('「」里引用的名称都写明了在哪个界面文件', () => {
    const quoted = readdirSync(GUIDE).flatMap((name) =>
      [...code(join(GUIDE, name)).matchAll(/「([^」]+)」/g)].map((m) => m[1].replace(/\s+/g, ' ')),
    );
    // 由常量拼出来的（{STATUS_LABEL.…}）取自界面同一份文字，「⋯」是图标按钮
    const names = quoted.filter((q) => !q.includes('{') && q !== '⋯');
    expect([...new Set(names)].sort()).toEqual(Object.keys(QUOTED).sort());
  });

  it.each(Object.entries(QUOTED))('界面上有「%s」', (name, file) => {
    expect(shows(file, name)).toBe(true);
  });
});
