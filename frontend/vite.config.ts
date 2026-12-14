// Vite 配置：React 插件 + Tailwind v4 插件 + 路径别名 + /api/* 反向代理到后端 8000 端口；
// 以及审核页材料面板（#246）用的 PDF.js 资源自托管（pdfjsAssets）
import fs from 'fs';
import path from 'path';
import { defineConfig, type Plugin } from 'vite';
import react from '@vitejs/plugin-react';
import tailwindcss from '@tailwindcss/vite';

const PDFJS_ROOT = path.resolve(__dirname, 'node_modules/pdfjs-dist');
const PDFJS_VERSION: string = JSON.parse(
  fs.readFileSync(path.join(PDFJS_ROOT, 'package.json'), 'utf8'),
).version;
// 目录名带版本号：nginx 对 /assets/ 长期缓存，升级 PDF.js 后不会用到旧版本的 cMap / 字体
const PDFJS_ASSETS_DIR = `assets/pdfjs-${PDFJS_VERSION}`;
// cMap 与标准字体（无嵌入字体的中文页要用）、wasm 解码器（JPEG 2000 / JBIG2 扫描图）、ICC 配置
const PDFJS_SUBDIRS = ['cmaps', 'standard_fonts', 'wasm', 'iccs'];

/**
 * PDF.js 运行时按目录地址取的资源随前端打包、自托管，不访问外部 CDN：
 * 构建时原样复制到 dist/assets/pdfjs-<版本>/，开发时由 dev server 直接从 node_modules 提供。
 * 只在材料面板打开 PDF 时按需请求，不进任何 JS chunk。
 */
function pdfjsAssets(): Plugin {
  return {
    name: 'pdfjs-assets',
    configureServer(server) {
      server.middlewares.use(`/${PDFJS_ASSETS_DIR}/`, (req, res, next) => {
        const rel = decodeURIComponent((req.url ?? '').split('?')[0]).replace(/^\/+/, '');
        const [sub] = rel.split('/');
        const file = path.resolve(PDFJS_ROOT, rel);
        if (!PDFJS_SUBDIRS.includes(sub) || !file.startsWith(PDFJS_ROOT + path.sep)) return next();
        if (!fs.existsSync(file) || !fs.statSync(file).isFile()) return next();
        const type = file.endsWith('.wasm') ? 'application/wasm' : 'application/octet-stream';
        res.setHeader('Content-Type', type);
        fs.createReadStream(file).pipe(res);
      });
    },
    generateBundle() {
      for (const sub of PDFJS_SUBDIRS) {
        for (const name of fs.readdirSync(path.join(PDFJS_ROOT, sub))) {
          if (name.startsWith('LICENSE')) continue;
          this.emitFile({
            type: 'asset',
            fileName: `${PDFJS_ASSETS_DIR}/${sub}/${name}`,
            source: fs.readFileSync(path.join(PDFJS_ROOT, sub, name)),
          });
        }
      }
    },
  };
}

export default defineConfig({
  plugins: [react(), tailwindcss(), pdfjsAssets()],
  define: {
    __PDFJS_ASSETS_DIR__: JSON.stringify(PDFJS_ASSETS_DIR),
  },
  resolve: {
    alias: {
      '@': path.resolve(__dirname, './src'),
    },
  },
  server: {
    port: 5173,
    proxy: {
      '/api': {
        target: 'http://localhost:8000',
        changeOrigin: true,
      },
    },
  },
});
