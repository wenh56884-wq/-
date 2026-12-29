import axios from 'axios'
import { ElMessage } from 'element-plus/es/components/message/index.mjs'

import router from '../router'

// 全局错误提示：同一文案 3 秒内只弹一次（按文案区分，不同错误互不压制）。
const ERROR_TOAST_WINDOW_MS = 3000
const lastErrorToastAt = new Map()

function showErrorOnce(message) {
  const now = Date.now()
  const last = lastErrorToastAt.get(message)
  if (last !== undefined && now - last < ERROR_TOAST_WINDOW_MS) return
  lastErrorToastAt.set(message, now)
  ElMessage.error(message)
}

// 按 error 判型：网络不通 / 超时 / 5xx / 4xx（含 Pydantic 422 校验数组）各有明确口径
function formatDetail(detail) {
  if (typeof detail === 'string' && detail.trim()) return detail
  if (Array.isArray(detail) && detail.length) {
    const first = detail[0]
    if (typeof first === 'string') return first
    if (first?.msg) {
      const loc = Array.isArray(first.loc) ? first.loc.filter((x) => x !== 'body').join('.') : ''
      return loc ? `${loc}: ${first.msg}` : first.msg
    }
  }
  return ''
}

function messageOf(error, status, detail) {
  const code = error?.code
  const text = typeof error?.message === 'string' ? error.message : ''
  if (code === 'ERR_NETWORK' || text.includes('Network Error')) {
    return '连不上服务器：请确认后端服务已启动（端口 8000）'
  }
  if (code === 'ECONNABORTED') {
    return '请求超时：数据量可能较大，请稍后重试'
  }
  const cleanDetail = formatDetail(detail)
  if (error?.response) {
    if (status >= 500) return `服务内部错误（HTTP ${status}），请联系运维查看日志`
    if (status === 403) {
      return cleanDetail || '当前账号无权访问此资源（HTTP 403）'
    }
    if (status === 409) {
      return cleanDetail || '操作冲突：资源状态已变更或重复提交（HTTP 409）'
    }
    if (status >= 400 && status < 500) {
      return cleanDetail || `请求失败（HTTP ${status}）`
    }
  }
  return cleanDetail || '请求失败'
}

// 页面内联错误提示复用同一判型口径：网络/超时/5xx/403/409/422 文案与全局拦截器一致。
// 返回 '请求失败' 时改用调用方给的兜底文案，避免页面只显示一句无意义的“请求失败”。
export function errorMessage(error, fallback = '请求失败') {
  const status = error?.response?.status
  const detail = error?.response?.data?.detail
  const message = messageOf(error, status, detail)
  return message === '请求失败' ? fallback : message
}

// axios 实例：开发态走 /api（Vite proxy rewrite 到后端根路径）；
// 生产构建由 FastAPI 同源托管，后端路由没有 /api 前缀，故直接走根路径
const http = axios.create({
  baseURL: import.meta.env.DEV ? '/api' : '/',
  timeout: 30000
})

export function saveSession(role, token, extra = {}) {
  localStorage.setItem('qh_token', token)
  localStorage.setItem('qh_role', role)
  Object.entries(extra).forEach(([key, value]) => {
    if (value !== undefined && value !== null) {
      localStorage.setItem(`qh_${key}`, String(value))
    }
  })
  // 广播登录事件：宠物等全局常驻组件监听后重拉登录态相关的数据
  window.dispatchEvent(new CustomEvent('qh:session'))
}

export function clearSession() {
  localStorage.removeItem('qh_token')
  localStorage.removeItem('qh_role')
  localStorage.removeItem('qh_student_no')
  localStorage.removeItem('qh_tenant_id')
  localStorage.removeItem('qh_enterprise_id')
}

export function currentRole() {
  return localStorage.getItem('qh_role') || ''
}

// 请求拦截：带 JWT
http.interceptors.request.use((config) => {
  const token = localStorage.getItem('qh_token')
  if (token) {
    config.headers.Authorization = `Bearer ${token}`
  }
  return config
})

// 响应拦截：只有 401（token 失效）才清登录态并回 /login；
// 403 是“已登录但无权访问该数据”（如跨租户/角色不符），应保留登录态并提示具体原因。
http.interceptors.response.use(
  (response) => response,
  async (error) => {
    const status = error?.response?.status
    let detail = error?.response?.data?.detail || error?.message || '请求失败'
    // 导出接口用 responseType:'blob'：失败时后端返回的 JSON 也包在 Blob 里，
    // 直接取 .detail 拿到的是 undefined，用户只会看到一句「请求失败」
    if (error?.response?.data instanceof Blob) {
      try {
        const parsed = JSON.parse(await error.response.data.text())
        if (parsed?.detail) detail = parsed.detail
      } catch {
        /* 非 JSON（真的是文件）就保留原提示 */
      }
    }
    // 登录请求本身的失败（口令错误 / 参数校验 / 网络异常）由登录页内联展示；
    // 不能当成“token 失效”清会话，也不重复弹全局错误。
    if (String(error?.config?.url || '').includes('/auth/login')) {
      return Promise.reject(error)
    }
    if (status === 401) {
      showErrorOnce('登录已失效，请重新登录')
      clearSession()
      router.push('/login')
      return Promise.reject(error)
    }
    // 宠物是陪伴层：接口失败由宠物气泡兜底，不弹全局错误
    // （proactive 每分钟轮询一次，后端不可用时否则会每分钟弹一条）
    if (String(error?.config?.url || '').startsWith('/pet/')) {
      return Promise.reject(error)
    }
    showErrorOnce(messageOf(error, status, detail))
    return Promise.reject(error)
  }
)

export default http
