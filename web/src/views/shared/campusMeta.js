// web/src/views/shared/campusMeta.js
// 职责：校园洞察两页（学生端 / 教师端）共用的活动类型、趋势、学习风格与整体评级映射。
// 纯展示映射：颜色与标签类型只影响观感，不参与任何数值计算。

export const ACT_META = {
  cert: { label: '证书', color: '#1951c3', tag: 'primary' },
  contest: { label: '竞赛', color: '#f5a623', tag: 'warning' },
  project: { label: '项目', color: '#4cb971', tag: 'success' }
}

export const AXIS_LABEL = { color: '#4e5969' }
export const SPLIT_LINE = { lineStyle: { color: '#e4e7ee' } }

export function actText(type) {
  return ACT_META[type]?.label || type || '—'
}

export function actTagType(type) {
  return ACT_META[type]?.tag || 'info'
}

export function trendType(t) {
  if (t === 'up') return 'success'
  if (t === 'down') return 'danger'
  return 'info'
}

export function trendText(t) {
  return { up: '上升', down: '下降', flat: '平稳' }[t] || '—'
}

export function styleType(label) {
  return { 高投入型: 'success', 稳健型: 'primary', 待激活: 'warning' }[label] || 'info'
}

export function overallColor(o) {
  return { green: '#4cb971', yellow: '#f0c808', red: '#e5484d' }[o] || '#9aa1ad'
}

export function overallType(o) {
  return { green: 'success', yellow: 'warning', red: 'danger' }[o] || 'info'
}

export function overallText(o) {
  return { green: '正常', yellow: '关注', red: '预警' }[o] || o || '—'
}
