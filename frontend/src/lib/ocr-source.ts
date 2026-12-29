// 出处文字里的 OCR / 扫描标记（#205）：判断字段是不是扫描识别来的、要不要标待核实。
// 只认系统或模型在出处里写的标记（如「（OCR识别，请核实）」「扫描验收报告」），不认《文件名》：
// 文件名本身常含「扫描件」「(OCR)」，文字版材料也会被误标待核实。判断前先去掉书名号括起的文件名。
// 后端同口径见 backend/app/services/ocr_source.py。前端标待核实只看出处文字、不读 channel：
// 扫描件来源的出处由后端补标「（OCR识别，请核实）」（extraction.mark_ocr_fields）。

// 书名号括起的文件名引用「《某合同.pdf》」；没闭合的书名号不当文件名，原样保留
const CITED_FILE_RE = /《[^》]*》/g;
const OCR_MARK_RE = /OCR|扫描/i;

/** 去掉出处里的《文件名》，只留位置描述与系统标记 */
export function stripCitedFilenames(src: string): string {
  return src.replace(CITED_FILE_RE, '');
}

/** 出处在《文件名》之外写了 OCR / 扫描（不分大小写）：字段来自扫描识别，待核实 */
export function isOcrSource(src: string): boolean {
  return OCR_MARK_RE.test(stripCitedFilenames(src));
}

/** 出处要标待核实：扫描识别的，或后端写了「待核实」（管辖法院、合同另有利率约定等推定值） */
export function isUncertainSource(src: string): boolean {
  return isOcrSource(src) || src.includes('待核实');
}
