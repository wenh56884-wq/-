// web/src/views/shared/warningLevel.js
// 职责：预警等级 → 文案 / 标签类型映射（教师端统一口径），只做展示映射，不参与任何判定。
// 学生端首页的等级文案带「预警」后缀，与教师端不同口径，故只复用这里的类型映射。

export const LEVEL_TEXT = { red: '红色', orange: '橙色', yellow: '黄色', none: '正常', unknown: '数据不足' }
export const LEVEL_TYPE = { red: 'danger', orange: 'warning', yellow: 'warning', none: 'success', unknown: 'info' }

export function levelText(level) {
  return LEVEL_TEXT[level] || level || '-'
}

export function levelType(level) {
  return LEVEL_TYPE[level] || 'info'
}
