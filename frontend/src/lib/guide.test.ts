// 使用说明不过时：写到的期限与后端配置一致，「」里引用的按钮、标签在界面上确实有
import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';
import * as limits from './guide-limits';

const SRC = join(__dirname, '..');
const GUIDE = join(SRC, 'components', 'guide');
const config = readFileSync(join(SRC, '..', '..', 'backend', 'app', 'config.py'), 'utf8');

/** 后端常量的默认值：直接写的数字，或 int(os.getenv("名称", "数字")) */
function backendDefault(name: string): number {
  const m = config.match(new RegExp(`^${name} = (?:int\\(os\\.getenv\\("${name}", "(\\d+)"\\)\\)|(\\d+))`, 'm'));
  return Number(m?.[1] ?? m?.[2]);
}

function sources(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const full = join(dir, name);
    if (full === GUIDE) return [];
    if (statSync(full).isDirectory()) return sources(full);
    return /\.tsx?$/.test(name) && !name.includes('.test.') ? [full] : [];
  });
}

/** 去掉注释：注释里提到的不算界面上有 */
const code = (file: string) =>
  readFileSync(file, 'utf8')
    .replace(/\/\*[\s\S]*?\*\//g, '')
    .replace(/^\s*\/\/.*$/gm, '');

describe('使用说明', () => {
  it.each(Object.entries(limits))('%s 与后端配置一致', (name, value) => {
    expect(value).toBe(backendDefault(name));
  });

  it('引用的按钮和标签在界面上都有', () => {
    const ui = sources(SRC).map(code).join('\n');
    const quoted = readdirSync(GUIDE).flatMap((name) =>
      [...code(join(GUIDE, name)).matchAll(/「([^」]+)」/g)].map((m) => m[1].replace(/\s+/g, ' ')),
    );
    // 由常量拼出来的（{STATUS_LABEL.…}）取自界面同一份文字，「⋯」是图标按钮
    const names = quoted.filter((q) => !q.includes('{') && q !== '⋯');
    expect(names.length).toBeGreaterThan(10);
    expect(names.filter((q) => !ui.includes(q))).toEqual([]);
  });
});
