// 前端编码约定测试：文件命名、文件头职责注释、前端不引入 docx 库、不加彩色左边条、
// 间距 / 圆角 / 阴影 / 颜色 / 图标只用设计系统里的几档、按钮有聚焦外圈、提醒条不手写（规则原先只写在文档里）
import { readdirSync, readFileSync, statSync } from 'node:fs';
import { basename, join, relative } from 'node:path';
import ts from 'typescript';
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

// 设计系统的几档（含义见 CODING_STANDARDS.md「间距、边框、圆角」）。前缀允许 sm: / hover: 等变体。
// 例外写「文件」或「文件: 类名」，都要有理由
const DESIGN_RULES = {
  间距: {
    re: /(?<![\w-])-?(?:[pm][xytrblse]?|gap(?:-[xy])?|space-[xy])-(?!(?:0|0\.5|1|1\.5|2|3|4|6)(?![\w.]))[\d[(][^\s'"`]*/g,
    allowed: [
      // 登录前页面是整屏版式，自成一套
      /^components\/auth\/Auth/,
      // 空状态、整块的占位要留白
      'components/cases/FailedCase.tsx: py-8',
      'components/register/RegisterEmpty.tsx: py-12',
      'components/review/MaterialPanel.tsx: py-10',
      'components/upload/FileDropzone.tsx: py-12',
      'components/upload/SplitPagePreview.tsx: py-10',
      // 使用说明是左右两栏的长文，栏距放宽
      'components/guide/GuideSection.tsx: gap-x-8',
      // 占位块凑成说明文字的行高，加载完不移位
      'components/accounts/AccountsPage.tsx: my-1.25',
      // 改动明细缩进到分公司名称下面，让开前面的「变更」标签
      'components/branches/BranchImportPreview.tsx: pl-12',
      // 让开输入框里的放大镜
      'components/register/RegisterFilterBar.tsx: pl-8',
      // 状态标签的内边距要和 shadcn Tabs 一样
      'components/register/StatusTabs.tsx: p-[3px]',
    ],
  },
  圆角: {
    re: /(?<=['"`\s:])rounded(?!(?:-[trblse]{1,2})?-(?:sm|md|lg|xl|full|none)(?![\w-]))(?=['"`\s-])[^\s'"`]*/g,
    allowed: [],
  },
  阴影: {
    re: /(?<![\w-])shadow(?:-(?:2xs|xs|sm|md|xl|2xl))?(?![\w-])/g,
    // 纸张、PDF 页面有阴影才像一页纸；状态标签的选中块与 shadcn Tabs 同款
    allowed: [
      'components/review/MaterialPanel.tsx',
      'components/upload/SplitPagePreview.tsx',
      'components/register/StatusTabs.tsx',
    ],
  },
  颜色: {
    re: new RegExp(
      `(?<![\\w-])(?:(?:bg|text|border(?:-[xytrblse])?|ring|fill|stroke|accent)-(?:${HUES}|gray|slate|zinc|neutral|stone)-\\d+|bg-white(?![\\w-]))`,
      'g',
    ),
    allowed: [
      // 起诉状预览标记和原文高亮要区分多种含义
      'components/preview/ComplaintPreview.tsx',
      'components/preview/PreviewMarksPanel.tsx',
      'components/review/MaterialPanel.tsx',
      'components/review/WordText.tsx',
      // PDF 页面是白纸；登录前页面整屏白底
      'components/upload/SplitPagePreview.tsx: bg-white',
      'components/upload/SplitPageThumb.tsx: bg-white',
      'components/auth/AuthLayout.tsx: bg-white',
    ],
  },
} satisfies Record<string, { re: RegExp; allowed: (string | RegExp)[] }>;

const parse = (source: string) =>
  ts.createSourceFile('source.tsx', source, ts.ScriptTarget.Latest, true);

/** 节点自己和里面的所有节点 */
function nodesIn(node: ts.Node): ts.Node[] {
  const nodes = [node];
  ts.forEachChild(node, (child) => void nodes.push(...nodesIn(child)));
  return nodes;
}

/** 对象里不带引号的键，如 cn({ shadow: on }) 里的 shadow，它就是类名 */
const isObjectKey = (node: ts.Node): node is ts.Identifier =>
  ts.isIdentifier(node) &&
  (ts.isPropertyAssignment(node.parent) || ts.isShorthandPropertyAssignment(node.parent)) &&
  node.parent.name === node;

/** 只在字符串（模板字符串按 ${} 分段）和对象的键里找类名，变量名、标签属性名、注释不算 */
const findClasses = (source: string, re: RegExp): string[] =>
  nodesIn(parse(source)).flatMap((node) => {
    if (isObjectKey(node)) return `'${node.text}'`.match(re) ?? [];
    const isString = ts.isStringLiteral(node) || ts.isTemplateLiteralToken(node);
    return (isString && node.getText().match(re)) || [];
  });

interface Tag {
  name: string;
  attrs: Record<string, string>;
  /** className 的原文；用到本文件的变量时附上变量的内容 */
  classes: string;
  /** 在哪种尺寸的 Button 里（buttonVariants、render={<Button />} 也算）；不在按钮里为 null */
  button: string | null;
}

/** 源码里的 JSX 标签 */
function jsxTags(source: string): Tag[] {
  const file = parse(source);
  // 不同组件里的变量可以同名，作用域交给 TypeScript 判断
  const host = {
    ...ts.createCompilerHost({}),
    getSourceFile: (name: string) => (name === file.fileName ? file : undefined),
  };
  const options = { noLib: true, noResolve: true, types: [] };
  const checker = ts.createProgram([file.fileName], options, host).getTypeChecker();
  const variableText = (node: ts.Node) => {
    if (!ts.isIdentifier(node)) return '';
    // 对象简写 { item } 里的 item 既是键也是变量，要找的是变量
    const symbol = ts.isShorthandPropertyAssignment(node.parent)
      ? checker.getShorthandAssignmentValueSymbol(node.parent)
      : checker.getSymbolAtLocation(node);
    const found = symbol?.valueDeclaration;
    return (found && ts.isVariableDeclaration(found) && found.initializer?.getText()) || '';
  };
  const tags: Tag[] = [];
  const visit = (node: ts.Node, button: string | null) => {
    const open = ts.isJsxElement(node)
      ? node.openingElement
      : ts.isJsxSelfClosingElement(node)
        ? node
        : null;
    let inside = button;
    if (open) {
      const name = open.tagName.getText();
      const props = open.attributes.properties.filter(ts.isJsxAttribute);
      const attrs = Object.fromEntries(
        props.map((a) => [a.name.getText(), a.initializer?.getText() ?? '']),
      );
      const className = props.find((a) => a.name.getText() === 'className')?.initializer;
      const used = className ? nodesIn(className).map(variableText) : [];
      tags.push({ name, attrs, button, classes: [attrs.className, ...used].join(' ') });
      const asButton = [name === 'Button' ? open.getText() : '', attrs.render, attrs.className].find(
        (text) => /<Button\b|buttonVariants\(/.test(text ?? ''),
      );
      if (asButton) inside = /\bsize[=:]\s*['"]([\w-]+)/.exec(asButton)?.[1] ?? 'default';
    }
    ts.forEachChild(node, (child) => visit(child, inside));
  };
  visit(file, null);
  return tags;
}

/** lucide 图标里不是 14 / 16 / 24px 的。按钮自带图标尺寸，只有 size-* 压得过它，h-* / w-* 不起作用 */
function oddIconSizes(source: string): string[] {
  const names = [...source.matchAll(/import \{([^}]*)\} from 'lucide-react'/g)]
    .flatMap((m) => m[1].split(','))
    .map((n) => n.trim().split(' as ').pop());
  return jsxTags(source)
    .filter((t) => names.includes(t.name))
    .flatMap(({ name, attrs, button, classes }) => {
      const sizes = classes.match(/(?<![\w-])(?:size|h|w)-[^\s'"`]+/g) ?? [];
      const bad = sizes.filter(
        (c) => !/-(?:3\.5|4|6)$/.test(c) || (button !== null && !c.startsWith('size-')),
      );
      if (attrs.size) bad.push(`size=${attrs.size}`);
      if (button?.endsWith('xs') && !sizes.some((c) => c.startsWith('size-')))
        bad.push('在 xs 按钮里没写 size-*，会变成 12px');
      return bad.map((b) => `${name} ${b}`);
    });
}

/**
 * 没有统一聚焦外圈的 <button>；buttonVariants() 自带。
 * 只在某种条件下才有外圈的写法认不出，靠评审
 */
const buttonsWithoutRing = (source: string) =>
  jsxTags(source)
    .filter((t) => t.name === 'button' && !/focus-visible:ring-3|buttonVariants\(/.test(t.classes))
    .map((t) => `<button className=${t.attrs.className ?? '（没写）'}>`);

/** 手写的提醒条：圆角、状态色边框和底色、整块的内边距都有。徽章内边距小，不算 */
const handmadeNotices = (source: string) =>
  jsxTags(source)
    .filter((t) =>
      [/\brounded-/, /\bborder-status-\w+-border\b/, /\bbg-status-\w+-bg\b/, /(?<![\w-])px?-[346]\b/].every(
        (re) => re.test(t.classes),
      ),
    )
    .map((t) => `<${t.name}>`);

/** 去掉注释再查，注释里提到类名不算 */
const withoutComments = (source: string) =>
  ts.createPrinter({ removeComments: true }).printFile(parse(source));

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

  /** 组件里查出来的，写成「文件: 哪一处」 */
  const findInComponents = (find: (source: string) => string[]) =>
    files
      .filter((f) => f.endsWith('.tsx'))
      .flatMap((f) =>
        find(withoutComments(readFileSync(join(SRC, f), 'utf8'))).map((hit) => `${f}: ${hit}`),
      );

  it.each(Object.entries(DESIGN_RULES))('%s只用设计系统里的几档', (_, { re, allowed }) => {
    const exempt = (hit: string) =>
      (allowed as (string | RegExp)[]).some((a) =>
        typeof a === 'string' ? hit === a || hit.startsWith(`${a}: `) : a.test(hit),
      );
    const bad = findInComponents((source) => findClasses(source, re)).filter(
      (hit) => !exempt(hit),
    );
    expect(bad).toEqual([]);
  });

  it('按钮有统一的聚焦外圈', () => {
    expect(findInComponents(buttonsWithoutRing)).toEqual([]);
  });

  it('提醒条用 layout/Notice，不手写', () => {
    const bad = findInComponents(handmadeNotices).filter(
      (hit) => !hit.startsWith('components/layout/Notice.tsx: '),
    );
    expect(bad).toEqual([]);
  });

  it('图标只用 14 / 16 / 24px 三档，不手画 svg', () => {
    // 系统标志和登录页的电梯是图形，不是图标
    const drawings = /^components\/(?:layout\/AppLogo|auth\/)/;
    const svg = findInComponents((source) => (source.includes('<svg') ? ['svg'] : []));
    expect(findInComponents(oddIconSizes)).toEqual([]);
    expect(svg.filter((hit) => !drawings.test(hit))).toEqual([]);
  });

  it.each([
    ['<X className="h-5 w-5" />', ['X h-5', 'X w-5']],
    ['<X className="size-[18px]" />', ['X size-[18px]']],
    ['<X size={18} />', ['X size={18}']],
    ['<X onClick={() => close()} className="size-5" />', ['X size-5']],
    ['<Button size="xs"><X /></Button>', ['X 在 xs 按钮里没写 size-*，会变成 12px']],
    ['<Button size="icon-xs"><X /></Button>', ['X 在 xs 按钮里没写 size-*，会变成 12px']],
    ['<Button size="sm"><X className="h-4" /></Button>', ['X h-4']],
    ['<a className={cn(buttonVariants())}><X className="h-4" /></a>', ['X h-4']],
    ['<Trigger render={<Button size="xs" />}><X /></Trigger>', ['X 在 xs 按钮里没写 size-*，会变成 12px']],
    ['<Button size="xs"><X className="size-3.5" /></Button>', []],
    ['<Button><X /></Button>', []],
    ['<X className="h-4 w-4" />', []],
    ['<p className="h-5" />', []],
    // 两个组件有同名的类名变量
    [
      'const A = () => { const c = "size-4"; return <X className={c} />; };' +
        'const B = () => { const c = "h-9 w-9"; return <div className={c} />; };',
      [],
    ],
    [
      'const A = () => { const c = "h-9 w-9"; return <X className={c} />; };' +
        'const B = () => { const c = "size-4"; return <div className={c} />; };',
      ['X h-9', 'X w-9'],
    ],
    ['const c = "h-9"; <X className={box({ c })} />', ['X h-9']],
  ])('图标尺寸检查：%s', (jsx, expected) => {
    expect(oddIconSizes(`import { X } from 'lucide-react';\n${jsx}`)).toEqual(expected);
  });

  it.each([
    ['<button className="text-xs hover:underline" />', 1],
    ['<button onClick={() => go()} />', 1],
    ['const item = "rounded-md"; <button className={item} />', 1],
    ['const item = "focus-visible:ring-3"; <button className={cn("p-2", item)} />', 0],
    ['<button className="focus-visible:ring-3 focus-visible:ring-ring/50" />', 0],
    ['<button className={cn(buttonVariants())} />', 0],
  ])('聚焦外圈检查：%s', (source, count) => {
    expect(buttonsWithoutRing(source)).toHaveLength(count);
  });

  it.each([
    ['<p className="rounded-md border border-status-review-border bg-status-review-bg px-3 py-2" />', 1],
    ['const T = { a: "border-status-missing-border bg-status-missing-bg" }; <div className={cn("rounded-lg p-3", T.a)} />', 1],
    ['<span className="rounded-sm border border-status-review-border bg-status-review-bg px-1.5 py-0.5" />', 0],
    ['<li className="bg-status-review-bg px-3 py-2" />', 0],
  ])('手写提醒条检查：%s', (source, count) => {
    expect(handmadeNotices(source)).toHaveLength(count);
  });

  it.each([
    ['间距', 'sm:px-5', true],
    ['间距', '-mt-[7px]', true],
    ['间距', 'p-14', true],
    ['间距', 'p-5.5', true],
    ['间距', 'my-1.25', true],
    ['间距', 'gap-1.5 p-4', false],
    ['间距', 'min-w-5 h-3.5', false],
    ['圆角', 'rounded bg-card', true],
    ['圆角', 'rounded-2xl', true],
    ['圆角', 'rounded-[10px]', true],
    ['圆角', 'rounded-lg', false],
    ['圆角', 'rounded-b-xl', false],
    ['阴影', 'hover:shadow-sm', true],
    ['阴影', 'shadow', true],
    ['阴影', 'shadow-lg', false],
    ['颜色', 'bg-amber-50', true],
    ['颜色', 'border-l-red-500', true],
    ['颜色', 'bg-white', true],
    ['颜色', 'bg-status-review-bg', false],
  ] as const)('%s检查：%s → %s', (rule, classes, expected) => {
    const hits = findClasses(`<p className="${classes}" />`, DESIGN_RULES[rule].re);
    expect(hits.length > 0).toBe(expected);
  });

  it.each([
    ['圆角', 'const { rounded } = props; <Box rounded className="p-4" />', []],
    ['阴影', 'const shadow = true; <Box shadow={shadow} />', []],
    ['间距', `cn('p-4', // 原来是 p-8\n'gap-2')`, []],
    ['颜色', `cn('bg-card', // 不用 bg-white\n'gap-2')`, []],
    ['间距', '<p className={`p-5 ${on ? "p-7" : `p-8 ${x}`} p-9 ${y} p-10`} />', ['p-5', 'p-7', 'p-8', 'p-9', 'p-10']],
    ['圆角', '<p className={`rounded ${x} rounded-${size}`} />', ['rounded', 'rounded-${']],
    ['阴影', `cn('p-2', { shadow: on })`, ['shadow']],
    ['阴影', `cn(on && [{ shadow }])`, ['shadow']],
    ['阴影', 'const c = { shadow: on }; cn(c)', ['shadow']],
    ['圆角', 'cn({ rounded })', ['rounded']],
  ] as const)('%s只查字符串和对象的键：%s', (rule, source, expected) => {
    expect(findClasses(source, DESIGN_RULES[rule].re)).toEqual(expected);
  });

  it('字符串里的 /* 不当成注释', () => {
    const source = '<><input accept="image/*" />{/* p-9 */}<p className="p-8" /></>';
    expect(findClasses(withoutComments(source), DESIGN_RULES.间距.re)).toEqual(['p-8']);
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
