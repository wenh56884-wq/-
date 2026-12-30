// web/src/composables/useAutoRefresh.js
// 职责：页面「自动刷新」开关——开启时按固定间隔重跑加载函数，关闭或卸载即清理定时器。
// 只负责定时器生命周期，不参与取数与任何数值处理。
import { onBeforeUnmount, watch } from 'vue'

export function useAutoRefresh(enabled, reload, interval = 30000) {
  let timer = null
  watch(enabled, (on) => {
    if (timer) clearInterval(timer)
    timer = on ? setInterval(reload, interval) : null
  })
  onBeforeUnmount(() => {
    if (timer) clearInterval(timer)
  })
}
