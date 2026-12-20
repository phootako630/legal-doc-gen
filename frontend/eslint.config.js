// ESLint 扁平配置：TypeScript 推荐规则 + React hooks 规则；shadcn 生成目录与构建产物不检查
import js from '@eslint/js';
import globals from 'globals';
import reactHooks from 'eslint-plugin-react-hooks';
import reactRefresh from 'eslint-plugin-react-refresh';
import tseslint from 'typescript-eslint';

export default tseslint.config(
  { ignores: ['dist', 'src/components/ui'] },
  {
    files: ['**/*.{ts,tsx}'],
    extends: [js.configs.recommended, ...tseslint.configs.recommended],
    languageOptions: { ecmaVersion: 2020, globals: globals.browser },
    plugins: { 'react-hooks': reactHooks, 'react-refresh': reactRefresh },
    rules: {
      // 只启用经典两条；插件新版 recommended 里的 React Compiler 系列规则会命中现有写法，暂不纳入
      'react-hooks/rules-of-hooks': 'error',
      'react-hooks/exhaustive-deps': 'warn',
      'react-refresh/only-export-components': ['warn', { allowConstantExport: true }],
      // 项目规范：strict mode 下不允许 any
      '@typescript-eslint/no-explicit-any': 'error',
    },
  },
  {
    // scripts/ 是本地运行的 Node 脚本（图标生成等）与其测试，用 Node 全局变量
    files: ['scripts/**/*.ts'],
    languageOptions: { globals: globals.node },
  },
  {
    // 项目规范：组件只管展示与交互，单文件不超过 200 行（业务逻辑放 src/lib/）。
    // 口径：不计空行与注释（CODING_STANDARDS.md 开头一段同此）。按物理行算，UploadStep（203 行）、
    // ReviewStep（223 行）超出，多出的是空行与说明业务意图的注释；按物理行卡会逼人删注释，与「复杂业务逻辑注释意图」相冲
    files: ['src/components/**/*.tsx'],
    rules: {
      'max-lines': ['error', { max: 200, skipBlankLines: true, skipComments: true }],
    },
  },
);
