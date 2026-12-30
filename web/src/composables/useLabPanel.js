// web/src/composables/useLabPanel.js
// 职责：实验室单场面板的取数三态（loading / error / data）与换场次重拉。
// 边界：URL 与错误文案沿用后端契约原样；只收口状态，不加工响应内容。
import { ref, watch } from 'vue'

import http from '../api/http'

/**
 * @param {() => number} sessionId 取当前场次编号的 getter
 * @param {string} segment         /interview/lab/{segment}/{session_id} 的段名
 * @param {() => void} [onReset]   换场次时除 data 外还要清掉的本地状态
 */
export function useLabPanel(sessionId, segment, onReset) {
  const data = ref(null)
  const loading = ref(false)
  const error = ref('')

  async function load() {
    if (!sessionId()) return
    loading.value = true
    error.value = ''
    try {
      const { data: res } = await http.get(`/interview/lab/${segment}/${Number(sessionId())}`)
      data.value = res || null
    } catch (err) {
      data.value = null
      error.value = err?.response?.data?.detail || err?.message || '请求失败'
    } finally {
      loading.value = false
    }
  }

  watch(
    sessionId,
    () => {
      data.value = null
      if (onReset) onReset()
      load()
    },
    { immediate: true }
  )

  return { data, loading, error, load }
}
