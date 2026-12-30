// web/src/views/shared/campusAi.js
// 职责：校园洞察两页共用的 AI 解读请求与 loading / error / 结果状态。
// 只透传后端返回内容与错误文案，不生成或改写任何数值。
import { ref } from 'vue'

import http from '../../api/http'

export function useCampusAi() {
  const ai = ref(null)
  const aiLoading = ref(false)
  const aiError = ref('')

  async function interpret(url, payload) {
    aiLoading.value = true
    aiError.value = ''
    try {
      // 大模型解读耗时可达分钟级，单独放宽超时
      const { data } = await http.post(url, payload, { timeout: 150000 })
      ai.value = data || null
    } catch (err) {
      ai.value = null
      aiError.value = err?.response?.data?.detail || 'AI 解读暂不可用，可点击「重新解读」重试'
    } finally {
      aiLoading.value = false
    }
  }

  return { ai, aiLoading, aiError, interpret }
}
