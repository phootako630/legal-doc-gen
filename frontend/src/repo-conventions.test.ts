// 前端编码约定测试：文件命名、文件头职责注释、前端不引入 docx 库、不加彩色左边条、
// 间距 / 圆角 / 阴影 / 颜色只用设计系统里的几档（规则原先只写在文档里）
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

// 设计系统的几档（含义见 CODING_STANDARDS.md「间距、边框、圆角」）。前缀允许 sm: / hover: 等变体
const DESIGN_RULES = {
  间距: {
    re: /(?<![\w-])-?(?:[pm][xytrblse]?|gap(?:-[xy])?|space-[xy])-(?:2\.5|3\.5|5|7|9|11|\[[^\]]+\])(?![\w.])/,
    // 登录前页面是整屏版式，自成一套；状态标签的内边距要和 shadcn Tabs 的 3px 一样
    allowed: [/^components\/auth\/Auth/, 'components/register/StatusTabs.tsx'],
  },
  圆角: { re: /(?<=['"`\s:])rounded(?=['"`\s])/, allowed: [] },
  阴影: {
    re: /(?<![\w-])shadow-(?:2xs|xs|sm|md|xl|2xl)(?![\w-])/,
    // 纸张、PDF 页面有阴影才像一页纸；状态标签的选中块与 shadcn Tabs 同款
    allowed: [
      'components/review/MaterialPanel.tsx',
      'components/upload/SplitPagePreview.tsx',
      'components/register/StatusTabs.tsx',
    ],
  },
  颜色: {
    re: new RegExp(`(?<![\\w-])(?:bg|text|border|ring|fill|stroke|accent)-(?:${HUES}|gray|slate|zinc|neutral|stone)-\\d`),
    // 起诉状预览标记和原文高亮要区分多种含义
    allowed: [
      'components/preview/ComplaintPreview.tsx',
      'components/preview/PreviewMarksPanel.tsx',
      'components/review/MaterialPanel.tsx',
      'components/review/WordText.tsx',
    ],
  },
} satisfies Record<string, { re: RegExp; allowed: (string | RegExp)[] }>;

/** 从 lucide-react 引入、又用类名写了尺寸的图标里，不是 14 / 16 / 24px 的 */
function oddIconSizes(source: string): string[] {
  const names = [...source.matchAll(/import \{([^}]*)\} from 'lucide-react'/g)]
    .flatMap((m) => m[1].split(','))
    .map((n) => n.trim())
    .filter(Boolean);
  return [...source.matchAll(/<([A-Z]\w*)\b([^>]*?)\/>/g)]
    .filter(([, name]) => names.includes(name))
    .flatMap(([, name, props]) =>
      [...props.matchAll(/(?<![\w-])(?:h|size)-([\d.]+)/g)]
        .filter(([, size]) => !['3.5', '4', '6'].includes(size))
        .map(([cls]) => `${name} ${cls}`),
    );
}

/** 去掉注释再查，注释里提到类名不算 */
const withoutComments = (source: string) =>
  source.replace(/\/\*[\s\S]*?\*\//g, '').replace(/^\s*\/\/.*$/gm, '');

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

  it.each(Object.entries(DESIGN_RULES))('%s只用设计系统里的几档', (_, { re, allowed }) => {
    const exempt = (f: string) =>
      (allowed as (string | RegExp)[]).some((a) => (typeof a === 'string' ? a === f : a.test(f)));
    const bad = files
      .filter((f) => f.endsWith('.tsx') && !exempt(f))
      .flatMap((f) => {
        const hit = withoutComments(readFileSync(join(SRC, f), 'utf8')).match(re);
        return hit ? [`${f}: ${hit[0]}`] : [];
      });
    expect(bad).toEqual([]);
  });

  it('图标只用 14 / 16 / 24px 三档，不手画 svg', () => {
    // 系统标志和登录页的电梯是图形，不是图标
    const drawings = /^components\/(?:layout\/AppLogo|auth\/)/;
    const bad = files
      .filter((f) => f.endsWith('.tsx'))
      .flatMap((f) => {
        const source = withoutComments(readFileSync(join(SRC, f), 'utf8'));
        const svg = !drawings.test(f) && source.includes('<svg') ? ['svg'] : [];
        return [...oddIconSizes(source), ...svg].map((hit) => `${f}: ${hit}`);
      });
    expect(bad).toEqual([]);
  });

  it('认得出图标尺寸不对', () => {
    const source = (cls: string) =>
      `import { Check, X } from 'lucide-react';\n<Check className="${cls}" /><p className="h-5" />`;
    expect(oddIconSizes(source('h-5 w-5'))).toEqual(['Check h-5']);
    expect(oddIconSizes(source('size-4 shrink-0'))).toEqual([]);
  });

  it.each([
    ['间距', 'sm:px-5', true],
    ['间距', '-mt-[7px]', true],
    ['间距', 'gap-1.5 p-4', false],
    ['间距', 'min-w-5 h-3.5', false],
    ['圆角', `'rounded bg-card'`, true],
    ['圆角', `'rounded-lg'`, false],
    ['阴影', 'hover:shadow-sm', true],
    ['阴影', 'shadow-lg', false],
    ['颜色', 'bg-amber-50', true],
    ['颜色', 'bg-status-review-bg', false],
  ] as const)('%s检查：%s → %s', (rule, source, expected) => {
    expect(DESIGN_RULES[rule].re.test(source)).toBe(expected);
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
