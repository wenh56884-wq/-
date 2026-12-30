// web/src/views/shared/chartRegistry.js
// 职责：页面级 ECharts 实例登记簿——按 key 惰性 init、整体 resize、整体 dispose。
// 只管实例生命周期，不碰任何图表配置与数据；各页仍各自 setOption。

import echarts from '../../utils/echarts'

/** 创建一本图表登记簿：charts 供页面直接取用，chartOf 按 key 惰性初始化。 */
export function createChartRegistry() {
  const charts = {}

  function chartOf(key, el) {
    if (!el) return null
    charts[key] = charts[key] || echarts.init(el)
    return charts[key]
  }

  function resizeAll() {
    Object.values(charts).forEach((chart) => chart?.resize())
  }

  function disposeAll() {
    Object.values(charts).forEach((chart) => chart?.dispose())
    Object.keys(charts).forEach((key) => delete charts[key])
  }

  return { charts, chartOf, resizeAll, disposeAll }
}
