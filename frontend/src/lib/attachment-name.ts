// 新增起诉登记时，从附件文件名拆出合同编号和被告名称（#392）；拆不准的留空，由管理员填
const FILE_EXT = /(\.(pdf|ofd|docx?|wps|xlsx?|et|jpe?g|png|tiff?|bmp|zip|rar|7z|eml|msg))+$/i;
const ORG =
  '(?:公司|集团|中心|医院|学校|大学|学院|委员会|合作社|酒店|工厂|银行|事务所|管理处|管理局|厂|局)';
const ORG_SUFFIX = new RegExp(`${ORG}([（(][^（()）]*[）)])?$`);
/** 扫描、拍照、另存时自动起的名字，字母后面是日期，不是合同编号：「scan20261223」「V20261223」 */
const DATED_FILE =
  /^(scan|img|image|pic|photo|doc|file|wps|v|ver)20\d{2}(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])$/i;
/** 编号前面紧挨着数字、字母（中间可隔符号、空格）：可能只认出了编号的后半截，如「2025AZ0012」 */
const NUMBER_STARTS_EARLIER = /[A-Za-z0-9][^\p{L}\p{N}]*$/u;
/**
 * 编号后面还接着数字、字母、短括号或「补」「等」「之一」「和 2」这类字样（中间可隔符号、空格）：可能漏了后半截，
 * 或不止一个编号，如「AH9000001-02」「AH9000001（1）」「AH9000001补1」「AH9000001等三份」
 */
const NUMBER_GOES_ON =
  /^[^\p{L}\p{N}（(【[]*([A-Za-z\p{N}]|[（(【[][^（()）【】[\]]{0,6}[）)】\]]|补|等|之[一二三四五六七八九十\d]|[和与及至][A-Za-z\d])/u;
/** 名称不是从头开始的：以数字、编号、括号，或「关于」「转发」「质保金」「紧急」这类字样开头 */
const NOT_NAME_START =
  /^(\d|[A-Za-z]+[^\p{L}\p{N}]*\d|[（(]|关于|转发|回复|申请|要求|原告|被告|附件|质保金|到期款|进度款|尾款|紧急)/u;
/** 不止一个主体、带着「某某诉某某」「关于某某」，或夹着没认出的编号（「合同AH 9000001某某公司」） */
const NOT_ONE_NAME = new RegExp(`诉|关于|${ORG}[与和及]|公司.*[^分]公司|\\d{4,}`);
const EDGE = /^[\s\-_—–/、，,.。+]+|[\s\-_—–/、，,.。+]+$/g;

export interface AttachmentName {
  contract_no: string;
  defendant: string;
}

/**
 * 从附件文件名拆出合同编号和被告名称，如「AH9000001南京虚构置业有限公司诉讼审批表.pdf」。
 *
 * 拆不准的留空，由管理员自己填：填错了不容易看出来，编号差一截就对不上案件，已经做了的也会显示「未开始」。
 * - 有几个编号，或编号前后还连着别的数字、字母、括号：都留空，这时名称里也可能混进了编号的一截；
 * - 编号前后都有内容（「张三AH9000001南京虚构公司」）：只填编号，不知道哪一段是名称；
 * - 名称不在「审批表」之前、不像单位名称、中间有空格（「张三 南京虚构公司」），或不止一个主体：名称留空。
 */
export function parseAttachmentName(name: string): AttachmentName {
  const base = name
    .replace(/[\p{Cc}\p{Cf}]/gu, '')
    .trim()
    .replace(/^.*\\/, '')
    .replace(/^([A-Za-z]:|file:|[~.]*)\/.*\//, '') // 只去完整路径；「AH9000001/02」里的斜杠属于编号
    .replace(/[Ａ-Ｚａ-ｚ０-９．]/g, (c) => String.fromCharCode(c.charCodeAt(0) - 0xfee0))
    .replace(FILE_EXT, '');
  const found = base.match(/[A-Za-z]+\d{4,}/g) ?? [];
  const numbers = [...new Set(found.filter((s) => !DATED_FILE.test(s)))];
  if (numbers.length > 1) return { contract_no: '', defendant: '' };
  const contract_no = numbers[0] ?? '';
  if (contract_no) {
    const around = base.split(contract_no);
    if (
      around.slice(0, -1).some((s) => NUMBER_STARTS_EARLIER.test(s)) ||
      around.slice(1).some((s) => NUMBER_GOES_ON.test(s))
    )
      return { contract_no: '', defendant: '' };
  }

  // 名称在「诉讼审批表」「起诉审批表」这类字样之前
  const end = base.search(/(诉讼|起诉|仲裁)?(案件)?审批表/);
  const head = end < 0 ? '' : base.slice(0, end);
  const parts = (contract_no ? head.split(contract_no) : [head])
    .map((s) => s.replace(EDGE, ''))
    .filter(Boolean);
  const defendant = parts.length === 1 ? parts[0] : '';
  const clean =
    /^[\u4e00-\u9fffA-Za-z0-9（）()·]+$/.test(defendant) &&
    ORG_SUFFIX.test(defendant) &&
    !NOT_NAME_START.test(defendant) &&
    !NOT_ONE_NAME.test(defendant);
  return { contract_no, defendant: clean ? defendant : '' };
}

/**
 * 粘贴或改动附件文件名后，两个框里各填什么。filled 是上一次自动填进去的：框里还是它就先清掉，免得留下前一个
 * 文件的编号；管理员手改过的保留，不覆盖。返回的 filled 是这一次自动填进去的，留给下一次用。
 */
export function fillFromAttachment(
  current: AttachmentName,
  filled: AttachmentName,
  name: string,
): { values: AttachmentName; filled: AttachmentName } {
  const parsed = parseAttachmentName(name);
  const kept = (key: keyof AttachmentName) =>
    current[key].trim() !== '' && current[key] !== filled[key];
  const pick = (key: keyof AttachmentName) => (kept(key) ? current[key] : parsed[key]);
  const auto = (key: keyof AttachmentName) => (kept(key) ? '' : parsed[key]);
  return {
    values: { contract_no: pick('contract_no'), defendant: pick('defendant') },
    filled: { contract_no: auto('contract_no'), defendant: auto('defendant') },
  };
}
