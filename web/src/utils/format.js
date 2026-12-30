// web/src/utils/format.js
// 职责：展示层纯函数——数值解析、一位小数、百分位夹取、颜色透明度、头像首字。
// 边界：只做展示口径，不改写后端原值；无值一律 null / '—'，绝不补 0。
// 说明：实验室多个面板此前各写一份同实现，收成一处后改一处即可全局对齐。

/** 无值（null / undefined / 空串 / 非有限数）→ null，否则返回有限数值 */
export function toNumber(v) {
  if (v === null || v === undefined || v === '') return null
  const n = Number(v)
  return Number.isFinite(n) ? n : null
}

/** 一位小数展示；无值给 —（不是 0） */
export function formatScore(v) {
  const n = toNumber(v)
  return n == null ? '—' : n.toFixed(1)
}

/** 夹到 0–100；无值保持 null，调用方据此不渲染进度条 */
export function clampPct(v) {
  const n = toNumber(v)
  if (n == null) return null
  return Math.min(100, Math.max(0, n))
}

/** #rrggbb → rgba()；非 6 位十六进制时退回中性灰 */
export function hexToRgba(hex, alpha) {
  const h = String(hex || '').replace('#', '')
  if (h.length !== 6) return `rgba(148, 163, 184, ${alpha})`
  const r = parseInt(h.slice(0, 2), 16)
  const g = parseInt(h.slice(2, 4), 16)
  const b = parseInt(h.slice(4, 6), 16)
  return `rgba(${r}, ${g}, ${b}, ${alpha})`
}

/** 头像首字：name 优先，其次 title，都没有给 ? */
export function initialOf(p) {
  const name = String(p?.name || p?.title || '?').trim()
  return name.charAt(0) || '?'
}
