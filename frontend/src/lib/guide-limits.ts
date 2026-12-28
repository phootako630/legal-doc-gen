// 使用说明里写到的期限与次数。都由后端 backend/app/config.py 决定，那边改了这里要一起改（guide.test.ts 会比对）；
// 上传大小、登记表天数另有出处（lib/upload-limits.ts、lib/register.ts），不在这里重复

/** 案件从发起起保留的天数 = CASE_RETENTION_DAYS */
export const CASE_RETENTION_DAYS = 7;
/** 邀请链接有效天数 = INVITE_LINK_DAYS */
export const INVITE_LINK_DAYS = 7;
/** 重设密码链接有效小时数 = RESET_LINK_HOURS */
export const RESET_LINK_HOURS = 24;
/** 同一账号连续输错几次后锁定 = LOGIN_MAX_FAILURES */
export const LOGIN_MAX_FAILURES = 5;
/** 锁定的分钟数 = LOGIN_LOCK_MINUTES */
export const LOGIN_LOCK_MINUTES = 15;
/** 原告信息表超过这么多天没更新就提醒 = BRANCH_TABLE_STALE_DAYS */
export const BRANCH_TABLE_STALE_DAYS = 90;
