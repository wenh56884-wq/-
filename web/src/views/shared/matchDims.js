// web/src/views/shared/matchDims.js
// 职责：企业端匹配维度 key → 中文标签，以及「原样展示」的空值口径。
// 只做展示映射与空值兜底，不四舍五入、不换算任何后端数值（0 是有效值，照常显示）。

export const DIM_LABELS = {
  major_match: '专业匹配',
  gpa_gate: '成绩门槛',
  skill_cover: '技能覆盖',
  interest_fit: '意向契合',
  soft_skills: '软技能',
  potential: '潜力'
}

export function dimLabel(key) {
  return DIM_LABELS[key] || key
}

export function displayScore(value) {
  // 原样展示：不做四舍五入、不换算；仅把「无值」统一显示为 —（0 是有效值，照常显示）
  if (value === null || value === undefined) return '—'
  if (typeof value === 'number' && Number.isNaN(value)) return '—'
  if (typeof value === 'string' && value.trim() === '') return '—'
  return value
}
