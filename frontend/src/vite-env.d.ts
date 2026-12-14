// Vite 客户端类型：import.meta.env 等
/// <reference types="vite/client" />

/** PDF.js 自托管资源目录（相对站点根，如 assets/pdfjs-5.4.624），由 vite.config.ts 注入 */
declare const __PDFJS_ASSETS_DIR__: string;
