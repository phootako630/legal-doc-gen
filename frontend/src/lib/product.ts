// 产品名称与副标题：React 界面（登录页、侧栏）显示产品名时从这里取。
// index.html 的 <title> 与后端 FastAPI title 写的是全称「安装合同纠纷起诉状生成系统」，在构建 / 运行时引用不到本文件，改名时一并修改
/** 登录页大标题按这里断行：不拆开「生成」「系统」 */
export const PRODUCT_NAME_LINES = ['起诉状', '生成系统'] as const;
export const PRODUCT_NAME = PRODUCT_NAME_LINES.join('');
export const PRODUCT_SUBTITLE = '安装合同纠纷';
