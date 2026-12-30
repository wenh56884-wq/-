// web/src/views/shared/format.js
// 职责：视图层纯展示格式化——只把后端原值转成可读文本，不重算任何业务数值。
// 破折号有「—」与「-」两种既有口径，按页面原样保留，不做统一（避免改动视觉）。

/** 比率 → 百分数，缺失显示长破折号 — */
export function pctEm(v) {
  return v === null || v === undefined ? '—' : `${(Number(v) * 100).toFixed(1)}%`
}

/** 比率 → 百分数，缺失显示短横线 - */
export function pctHyphen(v) {
  return v === null || v === undefined ? '-' : `${(Number(v) * 100).toFixed(1)}%`
}

/** 原值直出，缺失显示长破折号 — */
export function numEm(v) {
  return v === null || v === undefined ? '—' : v
}

/** 原值直出，缺失显示短横线 - */
export function numHyphen(v) {
  return v === null || v === undefined ? '-' : v
}
