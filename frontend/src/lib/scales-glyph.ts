// 天平图形（系统标志与站点图标）的唯一来源：图形元素（24×24 坐标）、站点图标的底色与布局，
// 以及按这些生成站点图标 SVG 的纯函数。AppLogo 由这里渲染；public/ 下的 favicon.svg / favicon.ico /
// apple-touch-icon.png 由 scripts/generate-icons.ts 从这里生成（pnpm icons），scripts/icons.test.ts
// 检查产物与这里一致。改图形只改本文件，再运行 pnpm icons 重新生成。

/** 图形的一个元素：只用到圆和路径两种，坐标都在 0 0 24 24 内 */
export type GlyphElement =
  | { kind: 'circle'; cx: number; cy: number; r: number }
  | { kind: 'path'; d: string };

/** 图形坐标系边长：元素坐标按 viewBox="0 0 24 24" 写 */
export const GLYPH_SIZE = 24;

/** 天平：顶部圆点、立柱、横梁、底座、两侧吊绳与托盘 */
export const SCALES_GLYPH: readonly GlyphElement[] = [
  { kind: 'circle', cx: 12, cy: 3.6, r: 1.6 },
  { kind: 'path', d: 'M11.1 5h1.8v13.2h-1.8z' },
  { kind: 'path', d: 'M3.2 6.6h17.6v1.8H3.2z' },
  { kind: 'path', d: 'M7 19.2c0-.66.54-1.2 1.2-1.2h7.6c.66 0 1.2.54 1.2 1.2V21H7z' },
  {
    kind: 'path',
    d:
      'M4.1 7.3 1.3 13.6h1.5L4.1 10.6l1.3 3h1.5L4.1 7.3Z' +
      'm15.8 0-2.8 6.3h1.5l1.3-3 1.3 3h1.5l-2.8-6.3Z',
  },
  { kind: 'path', d: 'M.8 14h6.6a3.3 3.3 0 0 1-6.6 0Zm15.8 0h6.6a3.3 3.3 0 0 1-6.6 0Z' },
];

/**
 * 站点图标的底色与布局（画布 32×32）。底色是主题藏蓝 --primary oklch(0.30 0.10 250) 换算的十六进制：
 * 站点图标是独立文件，用不了 CSS 变量。图形按原尺寸平移放在画布中间，纵向略下移让视觉居中。
 */
export const FAVICON_LAYOUT = {
  canvas: 32,
  cornerRadius: 7,
  background: '#002e5d',
  foreground: '#fff',
  offsetX: 4,
  offsetY: 4.2,
} as const;

/**
 * 站点图标形状：rounded 是圆角底（favicon.svg 及由它导出的 favicon.ico）；
 * square 是方形满底（apple-touch-icon.png：iOS 自己加圆角遮罩，图上再有圆角或透明会露出黑边）
 */
export type FaviconShape = 'rounded' | 'square';

const GENERATED_NOTE =
  '由 frontend/scripts/generate-icons.ts 从 src/lib/scales-glyph.ts 生成，勿手改；改图形后运行 pnpm icons';

function glyphElementSvg(el: GlyphElement): string {
  return el.kind === 'circle'
    ? `<circle cx="${el.cx}" cy="${el.cy}" r="${el.r}"/>`
    : `<path d="${el.d}"/>`;
}

/** 生成站点图标的完整 SVG 文本（末尾带换行）；rounded 的输出原样写进 favicon.svg，测试逐字比对 */
export function faviconSvg(shape: FaviconShape): string {
  const { canvas, cornerRadius, background, foreground, offsetX, offsetY } = FAVICON_LAYOUT;
  const rx = shape === 'rounded' ? ` rx="${cornerRadius}"` : '';
  return [
    `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${canvas} ${canvas}">`,
    `  <!-- ${GENERATED_NOTE} -->`,
    `  <rect width="${canvas}" height="${canvas}"${rx} fill="${background}"/>`,
    `  <g fill="${foreground}" transform="translate(${offsetX} ${offsetY})">`,
    ...SCALES_GLYPH.map((el) => `    ${glyphElementSvg(el)}`),
    '  </g>',
    '</svg>',
    '',
  ].join('\n');
}
