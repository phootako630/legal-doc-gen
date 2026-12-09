// 前端编码约定测试：文件命名、文件头职责注释、不用 docx 库生成 Word（规则原先只写在文档里）
import { readdirSync, readFileSync, statSync } from 'node:fs';
import { basename, join, relative } from 'node:path';
import { describe, expect, it } from 'vitest';

const SRC = join(__dirname);
// shadcn/ui 生成代码保持生成时原样（用 shadcn CLI 增改），不套项目约定。lib/utils.ts（cn 函数）也是
// shadcn init 生成的（components.json 的 aliases.utils 指向它），没有文件头注释；补上就改了生成代码
const GENERATED = ['components/ui/', 'lib/utils.ts'];

function walk(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const full = join(dir, name);
    return statSync(full).isDirectory() ? walk(full) : [full];
  });
}

const files = walk(SRC)
  .filter((f) => /\.(ts|tsx)$/.test(f) && !f.endsWith('.d.ts'))
  .map((f) => relative(SRC, f).split('\\').join('/'))
  .filter((f) => !GENERATED.some((g) => f.startsWith(g)));

describe('前端编码约定', () => {
  it('组件文件 PascalCase', () => {
    const bad = files.filter(
      (f) => f.startsWith('components/') && !/^[A-Z][A-Za-z0-9]*\.tsx$/.test(basename(f)),
    );
    expect(bad).toEqual([]);
  });

  it('lib 工具模块 kebab-case', () => {
    const bad = files.filter(
      (f) => f.startsWith('lib/') && !/^[a-z0-9]+(-[a-z0-9]+)*(\.test)?\.ts$/.test(basename(f)),
    );
    expect(bad).toEqual([]);
  });

  it('每个文件第一行是说明职责的注释', () => {
    const bad = files.filter((f) => !/^\s*(\/\/|\/\*)/.test(readFileSync(join(SRC, f), 'utf8')));
    expect(bad).toEqual([]);
  });

  it('Word 导出走 html-doc-generator，不引入 docx 库', () => {
    const pkg = JSON.parse(readFileSync(join(SRC, '..', 'package.json'), 'utf8'));
    const deps = { ...pkg.dependencies, ...pkg.devDependencies };
    expect(Object.keys(deps).filter((d) => /^docx($|-)/.test(d))).toEqual([]);
  });
});
