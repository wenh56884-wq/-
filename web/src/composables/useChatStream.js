// web/src/composables/useChatStream.js
// 职责：AI 对话共用链路——SSE 流式请求、一次性回退、气泡字段更新与滚动节流。
// 只透传后端字段与文案，不生成或改写任何数值与口径。
import { nextTick, reactive } from 'vue'

import http, { clearSession } from '../api/http'
import router from '../router'

function apiError(message, status) {
  const err = new Error(message)
  err.status = status
  return err
}

function streamUrl() {
  return `${import.meta.env.DEV ? '/api' : '/'}chat/stream`
}

/** 按空行切帧解析 SSE，逐帧回调 onEvent(eventName, payload) */
export async function streamChat(payload, onEvent) {
  const token = localStorage.getItem('qh_token')
  const resp = await fetch(streamUrl(), {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Accept: 'text/event-stream',
      ...(token ? { Authorization: `Bearer ${token}` } : {})
    },
    body: JSON.stringify(payload)
  })
  if (resp.status === 401) {
    clearSession()
    router.push('/login')
    throw apiError('登录已失效，请重新登录', 401)
  }
  if (!resp.ok || !resp.body) {
    let detail = ''
    try {
      detail = (await resp.json())?.detail || ''
    } catch {
      detail = ''
    }
    throw apiError(typeof detail === 'string' && detail ? detail : `请求失败（${resp.status}）`,
      resp.status)
  }

  const reader = resp.body.getReader()
  const decoder = new TextDecoder('utf-8')
  let buffer = ''
  const drain = () => {
    let cut
    while ((cut = buffer.indexOf('\n\n')) >= 0) {
      const frame = buffer.slice(0, cut)
      buffer = buffer.slice(cut + 2)
      let name = 'message'
      const dataLines = []
      for (const line of frame.split('\n')) {
        if (line.startsWith('event:')) name = line.slice(6).trim()
        else if (line.startsWith('data:')) dataLines.push(line.slice(5).trim())
      }
      if (!dataLines.length) continue
      try {
        onEvent(name, JSON.parse(dataLines.join('\n')))
      } catch {
        // 单帧损坏不影响后续帧
      }
    }
  }
  for (;;) {
    const { value, done } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true })
    drain()
  }
  buffer += decoder.decode()
  drain()
}

/** 对话列表滚动：立即滚到底 + 合并到下一帧的节流滚底 */
export function createChatScroller(listRef) {
  async function scrollBottom() {
    await nextTick()
    if (listRef.value) listRef.value.scrollTop = listRef.value.scrollHeight
  }

  let scrollQueued = false
  function scheduleScroll() {
    if (scrollQueued) return
    scrollQueued = true
    requestAnimationFrame(() => {
      scrollQueued = false
      scrollBottom()
    })
  }

  return { scrollBottom, scheduleScroll }
}

/** 助手气泡占位：字段与各页原实现保持一致，差异字段通过 extra 传入 */
export function createAssistantMessage(id, extra = {}) {
  return reactive({
    id,
    role: 'assistant',
    text: '',
    streaming: true,
    status: '正在理解问题…',
    trace_id: '-',
    degraded: false,
    tool: '',
    citations: [],
    steps: [],
    verdict: {},
    draft_mode: '',
    planner: '',
    attempts: 1,
    critic_version: '',
    graph_version: '',
    engine_version: '',
    calc_version: '',
    cost: 0,
    ...extra
  })
}

// 旧后端没有 /chat/stream 时退回一次性请求，保证回答不中断
async function sendOneShot({
  pending, content, history, started, term, sessionId, scheduleScroll,
  includeTerm = false, includeFollowups = false
}) {
  try {
    const { data } = await http.post('/chat', {
      query: content,
      term: term.value || null,
      session_id: sessionId.value,
      history
    })
    if (data?.session_id) sessionId.value = data.session_id
    const next = {
      text: data?.answer || '（本次没有返回内容）',
      trace_id: data?.trace_id || '-',
      degraded: Boolean(data?.degraded),
      tool: data?.tool || '',
      citations: data?.citations || [],
      steps: Array.isArray(data?.steps) ? data.steps : [],
      verdict: data?.verdict || {},
      draft_mode: data?.draft_mode || '',
      planner: data?.planner || '',
      attempts: Number(data?.attempts || 1),
      critic_version: data?.critic_version || '',
      graph_version: data?.graph_version || '',
      engine_version: data?.engine_version || '',
      calc_version: data?.calc_version || '',
      cost: Math.round(performance.now() - started),
      streaming: false,
      status: ''
    }
    if (includeTerm) next.term = data?.term || term.value
    if (includeFollowups) {
      next.followups = Array.isArray(data?.suggested_followups)
        ? data.suggested_followups : []
    }
    Object.assign(pending, next)
  } catch (err) {
    const detail = err?.response?.data?.detail || err?.message || '请求失败'
    pending.streaming = false
    pending.status = ''
    pending.error = typeof detail === 'string' ? detail : '请求失败'
  } finally {
    scheduleScroll()
  }
}

/**
 * 跑一轮流式对话：处理 status / replace / delta / done / error 事件，
 * 断流时给出未核验提示，404/405 自动退回一次性接口。
 */
export async function runChatStream({
  content,
  history,
  payload,
  pending,
  started,
  sending,
  term,
  sessionId,
  scrollBottom,
  scheduleScroll,
  includeTerm = false,
  includeFollowups = false,
  onAfterFinish
}) {
  let gotDone = false
  try {
    await streamChat(payload, (name, data) => {
      if (name === 'status') {
        pending.status = data?.text || pending.status
        if (data?.tool) pending.tool = data.tool
      } else if (name === 'replace') {
        pending.text = data?.text || ''
      } else if (name === 'delta') {
        pending.text += data?.text || ''
      } else if (name === 'done') {
        gotDone = true
        if (data?.session_id) sessionId.value = data.session_id
        if (data?.answer) pending.text = data.answer
        pending.trace_id = data?.trace_id || '-'
        if (includeTerm) pending.term = data?.term || term.value
        pending.degraded = Boolean(data?.degraded)
        pending.tool = data?.tool || pending.tool
        pending.citations = data?.citations || []
        if (includeFollowups) {
          pending.followups = Array.isArray(data?.suggested_followups)
            ? data.suggested_followups : []
        }
        pending.steps = Array.isArray(data?.steps) ? data.steps : []
        pending.verdict = data?.verdict || {}
        pending.draft_mode = data?.draft_mode || ''
        pending.planner = data?.planner || ''
        pending.attempts = Number(data?.attempts || 1)
        pending.critic_version = data?.critic_version || ''
        pending.graph_version = data?.graph_version || ''
        pending.engine_version = data?.engine_version || ''
        pending.calc_version = data?.calc_version || ''
        pending.cost = Math.round(performance.now() - started)
        pending.status = ''
        pending.streaming = false
      } else if (name === 'error') {
        const message = data?.message || '请求失败'
        pending.error = pending.text ? `生成中断，以上内容未核验：${message}` : message
      }
      scheduleScroll()
    })
    if (!gotDone) {
      pending.streaming = false
      pending.status = ''
      if (!pending.error) {
        pending.error = pending.text
          ? '连接中断：以上是不完整的生成内容，未经过 Critic 核验。'
          : '连接已断开，回答可能不完整。'
      }
    }
  } catch (err) {
    if (!pending.text && (err?.status === 404 || err?.status === 405)) {
      await sendOneShot({
        pending,
        content,
        history,
        started,
        term,
        sessionId,
        scheduleScroll,
        includeTerm,
        includeFollowups
      })
    } else if (err?.status !== 401) {
      pending.streaming = false
      pending.status = ''
      pending.error = err?.message || '请求失败'
      if (pending.text) {
        pending.error = `流式连接中断，以上内容未核验：${pending.error}`
      }
    }
  } finally {
    pending.streaming = false
    sending.value = false
    scrollBottom()
    if (onAfterFinish) onAfterFinish()
  }
}
