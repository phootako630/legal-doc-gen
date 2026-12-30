// 来源说明给律师看之前，把里面的英文字段名换成中文名：模型写来源时偶尔带上字段的英文名（如 defendant_address_ref）。
// 只在显示时换，不改字段里存的来源：后端规则按来源文字判断材料（如有没有「审批表」），中文名里正好有这些字，换早了会误判。
import { fieldNameMap } from './field-map';

const NAMES = new Map(Object.entries(fieldNameMap));

/** 《文件名》整段匹配、原样留下；其余的英文标识连同紧贴着它的引号一起匹配 */
const TOKEN_RE = /《[^》]*》|[`"'“「]?([A-Za-z0-9_]+)[`"'”」]?/g;

/** 英文字段名换成「中文名」，与字段表里的名称相同；不是字段名的英文不动 */
export function sourceText(src: string): string {
  return src.replace(TOKEN_RE, (match, token?: string) => {
    const name = token && NAMES.get(token);
    return name ? `「${name}」` : match;
  });
}
