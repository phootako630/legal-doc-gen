// 前端编码约定测试：文件命名、文件头职责注释、前端不引入 docx 库、不加彩色左边条（规则原先只写在文档里）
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

// 彩色左边条：只认几种常见写法，拆在 cn() 几个参数里、用窄色块拼的认不出，靠评审。
// 灰色分隔线（border-l border-border）不算；2px 起的左边框不论颜色都算
const LEFT_EDGE = /\bborder-[ls]\b(?!-(?:0|transparent)\b)/;
const THICK = /\bborder-[ls]-(?:[2-9]|\d\d|[[(])/;
const HUES =
  'red|orange|amber|yellow|lime|green|emerald|teal|cyan|' +
  'sky|blue|indigo|violet|purple|fuchsia|pink|rose';
const COLORED = new RegExp(
  `\\bborder-(?:[ls]-)?(?:primary|destructive|ring|status-|(?:${HUES})-)`,
);
const OTHER_BAR =
  /\bborder(?:Left|InlineStart)|\binset_(?!0(?:px)?_)[\d.]+(?:px|rem)_0(?:px)?_0/;

/** 按引号和换行切开，一段就是一个类名字符串：左边框和颜色写在同一段里才算一起用 */
function hasAccentBar(source: string): boolean {
  return source
    .split(/['"`\n]/)
    .some((s) => (LEFT_EDGE.test(s) && (THICK.test(s) || COLORED.test(s))) || OTHER_BAR.test(s));
}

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

  it('Word 文件由后端生成，前端不引入 docx 库', () => {
    const pkg = JSON.parse(readFileSync(join(SRC, '..', 'package.json'), 'utf8'));
    const deps = { ...pkg.dependencies, ...pkg.devDependencies };
    expect(Object.keys(deps).filter((d) => /^docx($|-)/.test(d))).toEqual([]);
  });

  it('卡片、列表项不加彩色左边条', () => {
    // 审核页选中字段的竖条是有意的例外，原因见 CODING_STANDARDS.md「界面与文案」。
    const allowed = ['components/review/FieldRow.tsx', 'components/review/FieldHeading.tsx'];
    const bad = files.filter(
      (f) =>
        f.endsWith('.tsx') &&
        !allowed.includes(f) &&
        hasAccentBar(readFileSync(join(SRC, f), 'utf8')),
    );
    expect(bad).toEqual([]);
  });

  it.each([
    'border-l-4 border-primary',
    'border-s-2 border-amber-400',
    'border-l border-red-500',
    'border-primary border-l',
    'border-l-red-500',
    'shadow-[inset_0.25rem_0_0_var(--color-primary)]',
    'style={{ borderLeft: 3 }}',
  ])('算彩色左边条：%s', (source) => {
    expect(hasAccentBar(source)).toBe(true);
  });

  it.each([
    'border-l',
    'border-l border-border',
    'border-l border-l-border',
    'border border-red-300',
    'border border-red-300 border-l-0',
    'border border-red-300 border-l-transparent',
    `'border-l' 'border-red-300'`,
    'shadow-[inset_0_0_0_1px_var(--color-primary)]',
  ])('不算彩色左边条：%s', (source) => {
    expect(hasAccentBar(source)).toBe(false);
  });
});
