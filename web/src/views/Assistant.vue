<template>
  <div class="page bento-page asst-page" :class="{ 'is-chat': mode === 'chat' }">
    <!-- 顶部模式切换：对话（AI 多智能体） / 联网搜索（直接检索外部网页） -->
    <div class="asst-mode-tabs">
      <button class="mode-tab" type="button" :class="{ 'is-on': mode === 'chat' }"
        @click="switchMode('chat')">
        <svg viewBox="0 0 24 24" class="mode-ico" aria-hidden="true">
          <path d="M21 11.5a8.38 8.38 0 0 1-.9 3.8 8.5 8.5 0 0 1-7.6 4.7 8.38 8.38 0 0 1-3.8-.9L3 21l1.9-5.7a8.38 8.38 0 0 1-.9-3.8 8.5 8.5 0 0 1 4.7-7.6 8.38 8.38 0 0 1 3.8-.9h.5a8.48 8.48 0 0 1 8 8v.5z" />
        </svg>
        对话
      </button>
      <button class="mode-tab" type="button" :class="{ 'is-on': mode === 'search' }"
        @click="switchMode('search')">
        <svg viewBox="0 0 24 24" class="mode-ico" aria-hidden="true">
          <path d="M11 19a8 8 0 1 0 0-16 8 8 0 0 0 0 16zM21 21l-4.35-4.35M11 3a8 8 0 0 1 0 16M3 11h16M11 3c2.5 2 2.5 14 0 16M11 3c-2.5 2-2.5 14 0 16" />
        </svg>
        联网搜索
      </button>
    </div>
    <template v-if="mode === 'chat'">
    <div class="asst-shell">
      <!-- ---------- 左栏：会话列表 ---------- -->
      <aside class="asst-sessions">
        <div class="sess-head">
          <span class="sess-head-title">会话</span>
          <button class="sess-new" type="button" :disabled="sending" @click="newSession">
            <svg viewBox="0 0 24 24" class="mini-ico"><path d="M12 5v14M5 12h14" /></svg>
            新对话
          </button>
        </div>

        <div v-loading="sessionsLoading" class="sess-list">
          <button v-for="s in sessions" :key="s.id" type="button" class="sess-item"
            :class="{ 'is-active': s.id === sessionId }" @click="openSession(s.id)">
            <span class="sess-title">{{ s.title || '未命名会话' }}</span>
            <span class="sess-meta">{{ s.updated_at || s.created_at || '' }}</span>
          </button>
          <div v-if="!sessionsLoading && !sessions.length" class="sess-empty">
            还没有历史会话，先问一句试试
          </div>
        </div>
      </aside>

      <!-- ---------- 中栏：对话 ---------- -->
      <section class="asst-main">
        <header class="asst-head">
          <div class="asst-id">
            <img class="asst-logo" :src="moyuImg" alt="AI" />
            <div class="asst-id-text">
              <div class="asst-name">启航智能助手</div>
              <div class="asst-sub">LangGraph 多智能体 · 数值经 Critic 回查</div>
            </div>
          </div>
          <button class="ghost-btn" type="button" @click="searchOpen = !searchOpen">
            {{ searchOpen ? '收起来源' : '查看来源' }}
          </button>
        </header>

        <div ref="listRef" class="asst-body">
          <div v-if="!messages.length" class="asst-empty">
            <div class="empty-title">{{ role === 'student' ? '你的学业与生涯智能体，随时为你规划下一步' : '有什么想问的？' }}</div>
            <div class="empty-sub">{{ role === 'student' ? '可以直接问预警原因、岗位匹配、能力差距或下一步行动建议。' : '数值只能来自确定性引擎；需要外部事实时开启「智能搜索」' }}</div>
            <div class="empty-qs">
              <button v-for="q in examples" :key="q" type="button" class="empty-q"
                :disabled="sending" @click="send(q)">
                <svg viewBox="0 0 24 24" class="q-icon" aria-hidden="true">
                  <path d="M12 2l1.9 5.6L19.5 9.5l-5.6 1.9L12 17l-1.9-5.6L4.5 9.5l5.6-1.9L12 2zM18 16l.8 2.2L21 19l-2.2.8L18 22l-.8-2.2L15 19l2.2-.8L18 16z" />
                </svg>
                <span class="q-title">{{ q }}</span>
                <span class="q-hint">{{ exampleHint(q) }}</span>
              </button>
            </div>
          </div>

          <div v-for="msg in messages" :key="msg.id" class="msg" :class="msg.role">
            <div class="avatar">{{ msg.role === 'user' ? '我' : 'AI' }}</div>
            <div class="bubble">
              <div v-if="msg.streaming && !msg.text" class="typing">
                <span class="dot"></span><span class="dot"></span><span class="dot"></span>
                <span class="typing-text">{{ msg.status || '意图识别 → 工具取数 → 生成 → Critic 回查…' }}</span>
              </div>
              <div v-else class="bubble-text">{{ msg.text }}<span v-if="msg.streaming" class="caret"></span></div>

              <div v-if="msg.streaming && msg.text" class="stream-status">
                {{ msg.status || '生成中 · 核验通过后生效' }}
              </div>

              <div v-if="msg.error" class="bubble-error">{{ msg.error }}</div>

              <div v-if="msg.citations && msg.citations.length" class="cite-list">
                <div class="cite-title">引用（点开可核对原文）</div>
                <div v-for="c in msg.citations" :key="c.no" class="cite-item">
                  <span class="cite-no">[{{ c.no }}]</span>
                  <a v-if="c.url" :href="c.url" target="_blank" rel="noopener">{{ c.title }}</a>
                  <span v-else class="cite-doc">{{ c.title }}</span>
                  <span v-if="c.page" class="cite-pos">第 {{ c.page }} 页</span>
                  <span v-else-if="c.chunk_no" class="cite-pos">第 {{ c.chunk_no }} 段</span>
                </div>
              </div>

              <div
                v-if="msg.role === 'assistant' && !msg.streaming && msg.data_sources && msg.data_sources.length"
                class="data-source-list"
              >
                <div class="data-source-title">数据来源</div>
                <div v-for="(src, i) in msg.data_sources" :key="i" class="data-source-item">
                  <span v-if="sourceField(src, 'table')" class="data-source-table">{{ sourceField(src, 'table') }}</span>
                  <span v-if="sourceField(src, 'engine_version')" class="data-source-ver">{{ sourceField(src, 'engine_version') }}</span>
                  <span v-if="sourceDay(src)" class="data-source-asof">截至 {{ sourceDay(src) }}</span>
                </div>
              </div>

              <AgentTracePanel
                v-if="msg.role === 'assistant' && !msg.streaming && msg.trace_id
                      && msg.trace_id !== '-' && msg.tool !== 'chitchat'"
                :trace="msg"
              />

              <div v-if="msg.role === 'assistant' && !msg.streaming" class="bubble-foot">
                <span v-if="msg.tool" class="chip">{{ msg.tool }}</span>
                <span v-if="msg.trace_id && msg.trace_id !== '-'" class="chip">
                  trace {{ msg.trace_id }}
                </span>
                <span v-if="msg.cost" class="chip">{{ msg.cost }} ms</span>
                <span v-if="msg.text" class="chip"
                  :class="msg.degraded ? 'chip-warn' : 'chip-ok'">
                  {{ msg.degraded ? '降级话术（未通过回查）' : '数值已回查' }}
                </span>
              </div>
            </div>
          </div>
        </div>

        <footer class="asst-compose">
          <input ref="sourceInput" class="source-file-input" type="file"
            accept=".pdf,.docx,.md,.txt" multiple @change="pickSources" />
          <div class="compose-box">
            <textarea v-model="query" class="compose-input" rows="1"
              :placeholder="role === 'student' ? '问问启航：预警解读、岗位匹配、能力提升…（Enter 发送）' : '给启航智能体发送消息，Enter 发送 / Shift+Enter 换行'"
              @keydown.enter.exact.prevent="send()" />

            <div v-if="sourceFiles.length" class="compose-attachments" aria-live="polite">
              <span class="compose-attachments-label">已附加资料</span>
              <span v-for="(file, index) in sourceFiles" :key="file.name + file.size + index" class="source-file-chip">
                <span class="source-file-name">{{ file.name }}</span>
                <button type="button" :aria-label="`移除 ${file.name}`" @click="removeSource(index)">×</button>
              </span>
            </div>
            <div v-if="sourceError" class="source-inline-error" role="alert">{{ sourceError }}</div>

            <div class="compose-foot">
              <div class="toggles">
                <button class="source-upload-btn compose-upload" type="button" :disabled="analyzingSources"
                  aria-label="添加资料" title="上传 PDF、DOCX、Markdown 或 TXT 资料"
                  @click="sourceInput?.click()">
                  <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 16V4m0 0L7 9m5-5 5 5M5 16v3h14v-3" /></svg>
                  资料
                </button>
                <button type="button" class="toggle" :class="{ 'is-on': deepThinking }"
                  :title="deepThinkingHint" @click="toggleDeep">
                  <span class="toggle-dot" />深度思考
                </button>
                <button type="button" class="toggle" :class="{ 'is-on': webSearch }"
                  title="开启后，提问会同时检索外部网页，右侧展示来源摘要" @click="toggleWeb">
                  <span class="toggle-dot" />智能搜索
                </button>
              </div>
              <button class="send-btn" type="button"
                :disabled="sending || analyzingSources || !query.trim()" @click="send()">
                {{ analyzingSources ? '分析中' : sending ? '生成中' : '发送' }}
              </button>
            </div>
          </div>
          <div class="compose-note">{{ composeNote }}</div>
        </footer>
      </section>

      <!-- ---------- 右栏：优先展示本次回答的引用，编号与正文 [n] 一致 ---------- -->
      <aside v-if="searchOpen" class="asst-search">
        <div class="search-head">
          <span class="search-title">{{ currentCitations.length ? '引用来源' : '搜索结果' }}</span>
          <button class="icon-btn" type="button" aria-label="收起" @click="searchOpen = false">
            <svg viewBox="0 0 24 24" class="mini-ico"><path d="M6 6l12 12M18 6L6 18" /></svg>
          </button>
        </div>

        <div v-loading="searchLoading" class="search-body">
          <div v-if="searchError" class="search-hint is-warn">{{ searchError }}</div>

          <template v-else-if="currentCitations.length">
            <div class="search-meta">
              本次回答引用 · {{ currentCitations.length }} 条 · 与正文 [n] 编号一致
            </div>
            <button v-for="c in currentCitations" :key="c.no" type="button" class="search-item"
              @click="c.url && openUrl(c.url)">
              <div class="search-item-title">{{ c.title }}</div>
              <!-- 知识库片段没有外链，别渲染成可点却打不开的按钮 -->
              <div v-if="c.url" class="search-item-host">{{ hostOf(c.url) }}</div>
              <div v-else class="search-item-host">知识库片段 · 无外链</div>
              <div v-if="c.snippet" class="search-item-snippet">{{ c.snippet }}</div>
              <span class="search-item-no">[{{ c.no }}]</span>
            </button>
          </template>

          <template v-else-if="searchResults.length">
            <div class="search-meta">
              {{ searchAnswer.engine_version || 'web-v1' }}
              <template v-if="searchAnswer.provider"> · {{ searchAnswer.provider }}</template>
              · {{ searchResults.length }} 条
            </div>
            <div class="search-hint is-warn">
              本次回答未带引用，以下为独立检索结果，与回答引用并非同一批
            </div>
            <button v-for="(r, i) in searchResults" :key="r.url + i" type="button" class="search-item"
              @click="openUrl(r.url)">
              <div class="search-item-title">{{ r.title || r.url }}</div>
              <div class="search-item-host">{{ hostOf(r.url) }}</div>
              <div v-if="r.snippet" class="search-item-snippet">{{ r.snippet }}</div>
              <span class="search-item-no">[{{ i + 1 }}]</span>
            </button>
          </template>

          <div v-else class="search-hint">
            开启「智能搜索」后提问，这里会显示外部网页来源与摘要。
          </div>
        </div>
      </aside>
    </div>
    </template>
    <template v-else>
      <WebSearch embedded />
    </template>
  </div>
</template>

<script setup>
import { computed, nextTick, onMounted, reactive, ref, watch } from 'vue'

import http, { clearSession, currentRole } from '../api/http'
import router from '../router'
import AgentTracePanel from '../components/agent/AgentTracePanel.vue'
import moyuImg from '../assets/deepseek-mo-yu.webp'
import WebSearch from './WebSearch.vue'

const EXAMPLES = {
  teacher: [
    '有哪些班级可以看？',
    'RJ2201 班有哪些红色预警学生？',
    '给我班级的整体学业情况',
    '公司制度里报销的住宿标准是多少？',
    '帮我跑一遍班级周报'
  ],
  student: [
    '我这学期的学业预警情况怎么样？',
    '有哪些岗位适合我？为什么？',
    '我和目标岗位之间差哪些能力？',
    '报销的住宿标准是多少？',
    '跑一遍求职体检'
  ]
}

// 推荐问题卡的静态副说明：只补语境，不改动 EXAMPLES 的提问文案。
const EXAMPLE_HINTS = {
  '有哪些班级可以看？': '列出你有权限的班级与人数口径',
  'RJ2201 班有哪些红色预警学生？': '按预警等级筛出名单，人数由引擎计算',
  '给我班级的整体学业情况': '看均分、及格率与预警分布的班级画像',
  '公司制度里报销的住宿标准是多少？': '从制度原文检索条款，附出处可核对',
  '帮我跑一遍班级周报': '汇总本周预警变化与待跟进学生',
  '我这学期的学业预警情况怎么样？': '看哪些门次亮灯、分别差多少分',
  '有哪些岗位适合我？为什么？': '按能力与岗位画像匹配，列出匹配依据',
  '我和目标岗位之间差哪些能力？': '逐项对比技能缺口，给出补强顺序',
  '报销的住宿标准是多少？': '从制度原文检索条款，附出处可核对',
  '跑一遍求职体检': '汇总预警、技能与岗位差距，给出行动清单'
}

function exampleHint(question) {
  return EXAMPLE_HINTS[question] || '点一下，让智能体按口径取数并给出依据'
}

// 数据来源片段：只认非空字符串，缺字段就返回空串，模板据此不渲染，避免 undefined 上屏。
function sourceField(src, key) {
  const value = src && typeof src === 'object' ? src[key] : ''
  return typeof value === 'string' && value.trim() ? value.trim() : ''
}

function sourceDay(src) {
  const text = sourceField(src, 'as_of')
  return /^\d{4}-\d{2}-\d{2}/.test(text) ? text.slice(0, 10) : ''
}

const role = currentRole()
const examples = computed(() => EXAMPLES[role] || EXAMPLES.student)

// 两种模式：对话（AI 多智能体）/ 联网搜索（直接检索外部网页）
const mode = ref('chat')

const term = ref('2025-2026-2')
const query = ref('')
const sending = ref(false)
const messages = ref([])
const sessionId = ref(null)
const listRef = ref(null)
let seq = 0

// 会话列表
const sessions = ref([])
const sessionsLoading = ref(false)

// 记住最后聊的会话：退出再进自动恢复上一轮对话，不用重新问
const LAST_SESS_KEY = 'qihang_asst_last_session'
watch(sessionId, (v) => {
  try {
    if (v) localStorage.setItem(LAST_SESS_KEY, String(v))
    else localStorage.removeItem(LAST_SESS_KEY)
  } catch (err) { /* 隐私模式等场景存不进就算了，不影响聊天 */ }
})

// 两个模式开关
const deepThinking = ref(false)
const webSearch = ref(false)

// 资料上传分析：文件只在本次请求内解析，不写入共享知识库。
const sourceInput = ref(null)
const sourceFiles = ref([])
const analysisPrompt = ref('')
const sourceUseKnowledge = ref(true)
const sourceUseWeb = ref(false)
const analyzingSources = ref(false)
const sourceError = ref('')
const canAnalyze = computed(() => Boolean(analysisPrompt.value.trim()) &&
  (sourceFiles.value.length > 0 || sourceUseKnowledge.value || sourceUseWeb.value))

// 右侧搜索来源
const searchOpen = ref(false)
const searchLoading = ref(false)
const searchError = ref('')
const searchAnswer = ref({})
const searchResults = computed(() => searchAnswer.value?.results || [])

// 右栏优先展示「当前回答」的引用：编号与正文里的 [n] 同源，不会各编各的号。
// 只有本次回答没带引用时才退回独立检索结果，并明确标注两者并非同一批。
const currentCitations = computed(() => {
  for (let i = messages.value.length - 1; i >= 0; i -= 1) {
    const m = messages.value[i]
    if (m.role === 'assistant' && (m.citations || []).length) return m.citations
  }
  return []
})

const deepThinkingHint = computed(() =>
  '深度思考：让智能体先拆解问题再逐项取数，步骤更多、响应更慢；数值仍由确定性引擎给出'
)

const composeNote = computed(() => {
  const bits = []
  if (webSearch.value) bits.push('智能搜索已开：提问会同时检索外部网页，来源在右侧')
  if (deepThinking.value) bits.push('深度思考已开：会先拆解问题再逐项取数')
  return bits.length ? bits.join(' · ') : '数值类回答一律经 Critic 回查，不通过会降级为不含数字的安全话术'
})

function hostOf(url) {
  try {
    return new URL(url).hostname.replace(/^www\./, '')
  } catch (err) {
    return ''
  }
}

function openUrl(url) {
  if (url) window.open(url, 'target_blank', 'noopener')
}

function toggleWeb() {
  webSearch.value = !webSearch.value
  if (webSearch.value) searchOpen.value = true
}

function toggleDeep() {
  deepThinking.value = !deepThinking.value
}

function pickSources(event) {
  const picked = Array.from(event?.target?.files || [])
  const known = new Set(sourceFiles.value.map((file) => `${file.name}:${file.size}:${file.lastModified}`))
  sourceFiles.value = [...sourceFiles.value, ...picked]
    .filter((file) => {
      const key = `${file.name}:${file.size}:${file.lastModified}`
      if (known.has(key)) return false
      known.add(key)
      return true
    })
    .slice(0, 6)
  if (sourceFiles.value.length >= 6 && picked.length > 6) {
    sourceError.value = '一次最多分析 6 份资料'
  } else {
    sourceError.value = ''
  }
  if (sourceInput.value) sourceInput.value.value = ''
}

function removeSource(index) {
  sourceFiles.value.splice(index, 1)
}

async function analyzeSources() {
  if (!canAnalyze.value || analyzingSources.value) return
  const task = analysisPrompt.value.trim()
  const names = sourceFiles.value.map((file) => file.name).join('、')
  const display = names ? `分析资料（${names}）：${task}` : `多来源分析：${task}`
  sourceError.value = ''
  analyzingSources.value = true
  push('user', display)
  const pending = reactive({
    id: ++seq,
    role: 'assistant',
    text: '',
    streaming: true,
    status: '正在读取资料 → 汇总来源 → 生成分析…',
    trace_id: '-',
    degraded: false,
    tool: 'source_analyze',
    citations: [],
    steps: [],
    cost: 0,
    error: ''
  })
  messages.value.push(pending)
  scrollBottom()
  const started = performance.now()
  try {
    const form = new FormData()
    form.append('query', task)
    form.append('use_knowledge_base', String(sourceUseKnowledge.value))
    form.append('use_web', String(sourceUseWeb.value))
    sourceFiles.value.forEach((file) => form.append('files', file, file.name))
    const { data } = await http.post('/chat/analyze', form)
    pending.text = data?.answer || '（本次没有返回分析内容）'
    pending.citations = Array.isArray(data?.citations) ? data.citations : []
    pending.degraded = Boolean(data?.degraded)
    pending.cost = Math.round(performance.now() - started)
    pending.status = data?.source_count ? `已读取 ${data.source_count} 个来源` : ''
    pending.streaming = false
    if (pending.citations.length) searchOpen.value = true
    const errors = Array.isArray(data?.errors) ? data.errors : []
    if (errors.length) pending.error = `部分来源未读取：${errors.map((item) => item.source).join('、')}`
    sourceFiles.value = []
    analysisPrompt.value = ''
  } catch (err) {
    pending.streaming = false
    pending.status = ''
    const status = err?.response?.status
    if (status === 401) {
      clearSession()
      router.push('/login')
      return
    }
    const detail = err?.response?.data?.detail || err?.message || '资料分析失败'
    pending.error = typeof detail === 'string' ? detail : '资料分析失败'
    sourceError.value = pending.error
  } finally {
    pending.streaming = false
    analyzingSources.value = false
    scheduleScroll()
  }
}

function switchMode(target) {
  mode.value = target
  // 切到搜索模式时收起右栏来源，避免两套面板叠在一起
  if (target === 'search') searchOpen.value = false
}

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

function apiError(message, status) {
  const err = new Error(message)
  err.status = status
  return err
}

function streamUrl() {
  return `${import.meta.env.DEV ? '/api' : '/'}chat/stream`
}

// 解析 SSE：按空行切帧，逐帧回调 onEvent(eventName, payload)
async function streamChat(payload, onEvent) {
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
    } catch (err) {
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
      } catch (err) {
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

// 流式不可用时退回一次性请求，保证回答不中断
async function sendOneShot(pending, content, history, started) {
  try {
    const { data } = await http.post('/chat', {
      query: content,
      term: term.value || null,
      session_id: sessionId.value,
      history
    })
    if (data?.session_id) sessionId.value = data.session_id
    Object.assign(pending, {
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
    })
  } catch (err) {
    const detail = err?.response?.data?.detail || err?.message || '请求失败'
    pending.streaming = false
    pending.status = ''
    pending.error = typeof detail === 'string' ? detail : '请求失败'
  } finally {
    scheduleScroll()
  }
}

// 联网搜索：与聊天并行发起，结果单独进右栏，不阻塞回答
async function runWebSearch(text) {
  searchLoading.value = true
  searchError.value = ''
  try {
    const { data } = await http.get('/web/search', { params: { q: text, top_k: 8 } })
    if (data?.configured === false) {
      searchAnswer.value = {}
      searchError.value = data.error || '当前未配置联网搜索密钥，本轮未检索外部网页'
    } else if (data?.error) {
      searchAnswer.value = {}
      searchError.value = data.error
    } else {
      searchAnswer.value = data || {}
      searchOpen.value = true
    }
  } catch (err) {
    searchAnswer.value = {}
    const status = err?.response?.status
    searchError.value = status === 404
      ? '联网搜索（实验性）暂不可用：搜索服务未就绪'
      : '联网搜索失败'
  } finally {
    searchLoading.value = false
  }
}

async function send(text) {
  const content = String(text ?? query.value).trim()
  if (!content || sending.value || analyzingSources.value) return

  if (sourceFiles.value.length) {
    analysisPrompt.value = content
    sourceUseWeb.value = webSearch.value
    query.value = ''
    await analyzeSources()
    return
  }

  const history = messages.value.slice(-8).map(({ role: r, text: body }) => ({
    role: r === 'user' ? 'user' : 'assistant',
    text: body
  }))

  push('user', content)
  query.value = ''
  sending.value = true
  const started = performance.now()

  // 联网搜索与聊天并行，右栏结果不阻塞回答
  if (webSearch.value) runWebSearch(content)

  const pending = reactive({
    id: ++seq,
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
    error: ''
  })
  messages.value.push(pending)
  scrollBottom()

  let gotDone = false
  try {
    await streamChat({
      query: content,
      term: term.value || null,
      session_id: sessionId.value,
      history,
      // 深度思考标记：随请求透传，供多步规划识别；数值仍由确定性引擎给出
      deep_thinking: Boolean(deepThinking.value)
    }, (name, data) => {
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
        pending.degraded = Boolean(data?.degraded)
        pending.tool = data?.tool || pending.tool
        pending.citations = data?.citations || []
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
      await sendOneShot(pending, content, history, started)
    } else if (err?.status !== 401) {
      pending.streaming = false
      pending.status = ''
      pending.error = err?.message || '请求失败'
      if (pending.text) pending.error = `流式连接中断，以上内容未核验：${pending.error}`
    }
  } finally {
    pending.streaming = false
    sending.value = false
    scrollBottom()
    loadSessions()
  }
}

function push(roleName, text, extra = {}) {
  seq += 1
  messages.value.push({ id: seq, role: roleName, text, ...extra })
  scrollBottom()
}

function newSession() {
  sessionId.value = null
  messages.value = []
  searchAnswer.value = {}
  searchError.value = ''
}
function toBubble(m) {
  seq += 1
  return {
    id: seq,
    role: m.role === 'user' ? 'user' : 'assistant',
    text: m.text || '',
    streaming: false,
    status: '',
    trace_id: m.trace_id || '-',
    degraded: Boolean(m.degraded),
    tool: m.tool || '',
    citations: m.citations || [],
    steps: [],
    cost: 0,
    error: ''
  }
}

async function openSession(sid) {
  if (sending.value) return
  try {
    const { data } = await http.get(`/chat/sessions/${sid}`)
    sessionId.value = sid
    messages.value = (data?.messages || []).map(toBubble)
    scrollBottom()
  } catch (err) {
    messages.value = []
  }
}

async function loadSessions() {
  sessionsLoading.value = true
  try {
    const { data } = await http.get('/chat/sessions', { params: { limit: 30 } })
    sessions.value = Array.isArray(data?.items) ? data.items : []
  } catch (err) {
    sessions.value = []
  } finally {
    sessionsLoading.value = false
  }
}

onMounted(async () => {
  await loadSessions()
  // 进页面自动恢复上次对话：优先回到记住的那个会话，没有就打开最近的会话
  if (sending.value || sessionId.value) return
  let saved = 0
  try {
    saved = Number(localStorage.getItem(LAST_SESS_KEY) || 0)
  } catch (err) {
    saved = 0
  }
  const target = sessions.value.find((s) => s.id === saved) || sessions.value[0]
  if (target) await openSession(target.id)
})
</script>

<style scoped>
/* 三栏铺满：100vh - 顶栏(64) - AI 问法条(~44) - 页面上下内边距(48) ≈ 156，留 4px 余量 */
.asst-page {
  min-height: 540px;
}

/* 对话模式：铺满视口（顶栏 + AI 问法条 + 模式条 + 上下内边距） */
.asst-page.is-chat {
  height: calc(100vh - 200px);
  min-height: 540px;
}

/* ---------- 顶部模式切换条 ---------- */
.asst-mode-tabs {
  display: flex;
  gap: 8px;
  margin-bottom: 16px;
}

.mode-tab {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 7px 16px;
  border: 1px solid var(--bento-border-strong);
  border-radius: 999px;
  background: #ffffff;
  font-size: 14px;
  color: var(--bento-sub);
  cursor: pointer;
  transition:
    border-color 180ms var(--bento-ease),
    background-color 180ms var(--bento-ease),
    color 180ms var(--bento-ease);
}

.mode-tab:hover {
  border-color: var(--bento-accent);
}

.mode-tab.is-on {
  border-color: var(--bento-accent);
  background: var(--bento-accent-soft);
  color: var(--bento-accent);
}

.mode-ico {
  width: 15px;
  height: 15px;
  fill: none;
  stroke: currentColor;
  stroke-width: 2;
  stroke-linecap: round;
  stroke-linejoin: round;
}

.asst-shell {
  /* 窄屏时右栏转 absolute，必须有这个定位上下文，否则会相对 body 飘走 */
  position: relative;
  display: flex;
  height: 100%;
  gap: 14px;
}

/* ---------- 左栏 ---------- */
.asst-sessions {
  display: flex;
  flex-direction: column;
  flex: 0 0 220px;
  min-width: 0;
  border: 1px solid var(--bento-border);
  border-radius: var(--bento-radius);
  background: var(--bento-surface);
  box-shadow: var(--bento-shadow);
  overflow: hidden;
}

.sess-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 14px 14px 10px;
  border-bottom: 1px solid var(--bento-border);
}

.sess-head-title {
  font-size: 14px;
  font-weight: 600;
  color: var(--bento-text);
}

.sess-new {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 5px 10px;
  border: 1px solid var(--bento-border-strong);
  border-radius: 999px;
  background: #ffffff;
  font-size: 13.5px;
  color: var(--bento-sub);
  cursor: pointer;
  transition:
    border-color 180ms var(--bento-ease),
    color 180ms var(--bento-ease),
    background-color 180ms var(--bento-ease);
}

.sess-new:hover:not(:disabled) {
  border-color: var(--bento-accent);
  background: var(--bento-accent-soft);
  color: var(--bento-accent);
}

.sess-new:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.sess-list {
  flex: 1 1 auto;
  overflow-y: auto;
  padding: 8px;
}

.sess-item {
  display: flex;
  flex-direction: column;
  gap: 5px;
  width: 100%;
  padding: 10px 12px;
  border: 1px solid transparent;
  border-radius: var(--bento-radius-sm);
  background: transparent;
  text-align: left;
  cursor: pointer;
  transition: background-color 180ms var(--bento-ease);
}

.sess-item:hover {
  background: #f7f8fd;
}

.sess-item.is-active {
  border-color: #baccf0;
  background: var(--bento-accent-soft);
}

.sess-title {
  font-size: 14px;
  line-height: 1.5;
  color: var(--bento-text);
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}

.sess-item.is-active .sess-title {
  color: var(--bento-accent);
  font-weight: 600;
}

.sess-meta {
  font-size: 13px;
  color: var(--bento-mute);
}

.sess-empty {
  padding: 22px 12px;
  font-size: 14px;
  line-height: 1.8;
  color: var(--bento-mute);
  text-align: center;
}

/* ---------- 中栏 ---------- */
.asst-main {
  display: flex;
  flex-direction: column;
  flex: 1 1 auto;
  min-width: 0;
  border: 1px solid var(--bento-border);
  border-radius: var(--bento-radius);
  background: var(--bento-surface);
  box-shadow: var(--bento-shadow);
  overflow: hidden;
}

.asst-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 12px 18px;
  border-bottom: 1px solid var(--bento-border);
}

/* ---------- 资料上传 ---------- */
.source-file-input {
  display: none;
}

.source-upload-btn {
  min-height: 38px;
  border-radius: 9px;
  cursor: pointer;
  font-size: 13.5px;
  transition: border-color 180ms var(--bento-ease), background-color 180ms var(--bento-ease), color 180ms var(--bento-ease), opacity 180ms var(--bento-ease);
}

.source-upload-btn {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  flex: 0 0 auto;
  padding: 0 13px;
  border: 1px dashed #8eabe3;
  background: #ffffff;
  color: #315db1;
  font-weight: 650;
}

.source-upload-btn svg {
  width: 17px;
  height: 17px;
  fill: none;
  stroke: currentColor;
  stroke-linecap: round;
  stroke-linejoin: round;
  stroke-width: 1.8;
}

.source-upload-btn:hover:not(:disabled) {
  border-color: #315db1;
  background: #eff4ff;
}

.source-file-list {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  min-width: 0;
}

.source-file-chip {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  max-width: 220px;
  padding: 5px 7px 5px 9px;
  border: 1px solid #d7e2f7;
  border-radius: 8px;
  background: #ffffff;
  color: #35435f;
  font-size: 12.5px;
}

.source-file-name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.source-file-chip button {
  width: 22px;
  height: 22px;
  padding: 0;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: #71809a;
  cursor: pointer;
  font-size: 17px;
  line-height: 1;
}

.source-file-chip button:hover {
  background: #eef2f9;
  color: #1f2a44;
}

.source-upload-btn:disabled {
  opacity: .48;
  cursor: not-allowed;
}

.asst-id {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
}

.asst-logo {
  width: 32px;
  height: 32px;
  flex: 0 0 32px;
  border-radius: 9px;
  object-fit: cover;
  background: var(--bento-accent-soft);
}

.asst-name {
  font-size: 14px;
  font-weight: 600;
  color: var(--bento-text);
}

.asst-sub {
  font-size: 13px;
  color: var(--bento-mute);
}

.ghost-btn {
  padding: 5px 12px;
  border: 1px solid var(--bento-border-strong);
  border-radius: 999px;
  background: #ffffff;
  font-size: 13.5px;
  color: var(--bento-sub);
  cursor: pointer;
}

.ghost-btn:hover {
  border-color: var(--bento-accent);
  color: var(--bento-accent);
}

.asst-body {
  flex: 1 1 auto;
  overflow-y: auto;
  min-height: 0;
  padding: 12px 18px 18px;
}

.asst-empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: flex-start;
  height: 100%;
  gap: 8px;
  padding: clamp(24px, 6vh, 58px) 12px 18px;
  text-align: center;
}

.empty-title {
  max-width: 32ch;
  font-size: clamp(18px, 1.8vw, 22px);
  font-weight: 650;
  line-height: 1.35;
  color: var(--bento-text);
  text-wrap: balance;
}

.empty-sub {
  max-width: 46ch;
  font-size: 13.5px;
  line-height: 1.65;
  color: var(--bento-mute);
}

.empty-qs {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: 8px;
  width: 100%;
  margin-top: 8px;
  max-width: 680px;
}

/* 推荐问题卡：24px 图标 + 主文案 + 一行副说明；渐变竖条与光晕走 tech.css token。 */
.empty-q {
  position: relative;
  display: grid;
  grid-template-columns: 24px minmax(0, 1fr);
  column-gap: 8px;
  row-gap: 3px;
  align-items: center;
  min-width: 0;
  min-height: 58px;
  padding: 10px 13px 10px 12px;
  border: 1px solid var(--bento-border);
  border-radius: 12px;
  background: #ffffff;
  text-align: left;
  cursor: pointer;
  transition:
    transform 180ms var(--tech-ease, cubic-bezier(0.16, 1, 0.3, 1)),
    opacity 180ms var(--tech-ease, cubic-bezier(0.16, 1, 0.3, 1));
}

.empty-q::before {
  content: '';
  position: absolute;
  left: 0;
  top: 8px;
  bottom: 8px;
  width: 3px;
  border-radius: 999px;
  background: var(--tech-gradient);
  opacity: 0;
  pointer-events: none;
  transition: opacity 180ms var(--tech-ease, cubic-bezier(0.16, 1, 0.3, 1));
}

.empty-q::after {
  content: '';
  position: absolute;
  inset: 0;
  border-radius: inherit;
  box-shadow: var(--tech-glow);
  opacity: 0;
  pointer-events: none;
  transition: opacity 180ms var(--tech-ease, cubic-bezier(0.16, 1, 0.3, 1));
}

.empty-q:hover:not(:disabled) {
  transform: translateY(-2px);
}

.empty-q:hover:not(:disabled)::before,
.empty-q:hover:not(:disabled)::after {
  opacity: 1;
}

.empty-q:focus-visible {
  outline: 2px solid var(--bento-accent);
  outline-offset: 2px;
}

.empty-q:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

.q-icon {
  grid-column: 1;
  grid-row: 1 / 3;
  width: 24px;
  height: 24px;
  fill: none;
  stroke: var(--bento-accent);
  stroke-width: 1.6;
  stroke-linecap: round;
  stroke-linejoin: round;
}

.q-title {
  grid-column: 2;
  min-width: 0;
  font-size: 14px;
  font-weight: 600;
  line-height: 1.5;
  color: var(--bento-text);
}

.q-hint {
  grid-column: 2;
  min-width: 0;
  font-size: 12px;
  line-height: 1.5;
  color: var(--bento-sub);
}

/* 消息 */
.msg {
  display: flex;
  gap: 10px;
  margin-bottom: 18px;
}

.msg.user {
  flex-direction: row-reverse;
}

.avatar {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  flex: 0 0 28px;
  border-radius: 9px;
  background: var(--bento-accent-soft);
  font-size: 13px;
  font-weight: 600;
  color: var(--bento-accent);
}

.msg.user .avatar {
  /* Apple 蓝实底，替代原来的蓝紫渐变 */
  background: #1951c3;
  color: #ffffff;
}

.bubble {
  position: relative;
  max-width: min(78%, 720px);
  padding: 11px 14px;
  border-radius: 14px;
  background: #f7f8fa;
  font-size: 14px;
  line-height: 1.85;
  color: var(--bento-text);
  word-break: break-word;
}

/* assistant 气泡左侧靛蓝渐变竖条；只动边与底，正文字号行高不变。 */
.msg.assistant > .bubble::before {
  content: '';
  position: absolute;
  left: 0;
  top: 10px;
  bottom: 10px;
  width: 2px;
  border-radius: 999px;
  background: linear-gradient(180deg, #123a8f, #3f70d4);
  pointer-events: none;
}

.msg.user .bubble {
  background: rgba(25, 81, 195, 0.06);
  color: var(--bento-text);
}

.bubble-text {
  white-space: pre-wrap;
}

.caret {
  display: inline-block;
  width: 6px;
  height: 14px;
  margin-left: 2px;
  background: var(--bento-accent);
  vertical-align: -2px;
  animation: blink 1s steps(2, start) infinite;
}

@keyframes blink {
  to {
    visibility: hidden;
  }
}

.typing {
  display: flex;
  align-items: center;
  gap: 5px;
}

.dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: #1951c3;
  animation: bounce 1.2s infinite;
}

.dot:nth-child(2) {
  animation-delay: 0.15s;
}

.dot:nth-child(3) {
  animation-delay: 0.3s;
}

@keyframes bounce {
  0%, 60%, 100% {
    transform: translateY(0);
  }
  30% {
    transform: translateY(-4px);
  }
}

.typing-text {
  margin-left: 4px;
  font-size: 13.5px;
  color: var(--bento-mute);
}

.stream-status {
  margin-top: 6px;
  font-size: 13px;
  color: var(--bento-mute);
}

.bubble-error {
  margin-top: 8px;
  padding: 6px 10px;
  border-radius: 8px;
  background: #fff2f0;
  font-size: 13.5px;
  color: #cf1322;
}

.cite-list {
  margin-top: 10px;
  padding-top: 8px;
  border-top: 1px dashed var(--bento-border-strong);
}

.cite-title {
  margin-bottom: 5px;
  font-size: 13px;
  color: var(--bento-mute);
}

.cite-item {
  display: flex;
  align-items: baseline;
  gap: 6px;
  font-size: 14px;
  line-height: 1.8;
}

.cite-no {
  color: var(--bento-accent);
  font-weight: 600;
}

.cite-item a {
  color: var(--bento-accent);
  text-decoration: none;
  word-break: break-all;
}

.cite-item a:hover {
  text-decoration: underline;
}

.cite-pos {
  font-size: 12.5px;
  color: var(--bento-mute);
}

/* 数据来源：口径对齐创新全景页的 source_table / engine_version / as_of，视觉比引用更轻。 */
.data-source-list {
  margin-top: 10px;
  padding: 7px 10px;
  border-left: 3px solid var(--bento-accent);
  border-radius: 8px;
  background: rgba(25, 81, 195, 0.04);
  font-size: 12px;
}

.data-source-title {
  margin-bottom: 4px;
  font-size: 12px;
  font-weight: 600;
  color: var(--bento-sub);
}

.data-source-item {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 5px 8px;
  min-width: 0;
  line-height: 1.7;
}

.data-source-table {
  min-width: 0;
  overflow-wrap: anywhere;
  font-family: var(--cf-font-mono, ui-monospace, 'SF Mono', Menlo, Consolas, monospace);
  font-size: 12px;
  color: var(--bento-text);
}

.data-source-ver {
  flex: 0 0 auto;
  padding: 1px 7px;
  border: 1px solid rgba(25, 81, 195, 0.22);
  border-radius: 999px;
  background: rgba(25, 81, 195, 0.06);
  font-size: 11.5px;
  color: var(--bento-accent);
  white-space: nowrap;
}

.data-source-asof {
  font-size: 12px;
  color: var(--bento-sub);
}

.bubble-foot {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 9px;
}

.chip {
  padding: 2px 8px;
  border-radius: 999px;
  background: #ffffff;
  border: 1px solid var(--bento-border);
  font-size: 12.5px;
  color: var(--bento-mute);
}

.chip-ok {
  border-color: #cfe9d6;
  color: #0f9d58;
}

.chip-warn {
  border-color: #ffd8bf;
  color: #d46b08;
}

/* 输入区 */
.asst-compose {
  padding: 10px 18px 10px;
  border-top: 1px solid var(--bento-border);
  background: rgba(255, 255, 255, .96);
}

.compose-box {
  border: 1px solid var(--bento-border-strong);
  border-radius: 14px;
  background: #ffffff;
  transition: border-color 180ms var(--bento-ease);
}

.compose-box:focus-within {
  border-color: var(--bento-accent);
}

.compose-input {
  display: block;
  width: 100%;
  min-height: 44px;
  max-height: 112px;
  padding: 9px 14px 5px;
  border: none;
  outline: none;
  resize: none;
  background: transparent;
  font-family: inherit;
  font-size: 14px;
  line-height: 1.7;
  color: var(--bento-text);
}

.compose-attachments {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  padding: 0 14px 7px;
}

.compose-attachments-label {
  color: var(--bento-mute);
  font-size: 12px;
  white-space: nowrap;
}

.compose-attachments .source-file-chip {
  max-width: min(260px, 100%);
  padding-top: 4px;
  padding-bottom: 4px;
}

.source-inline-error {
  margin: 0 14px 7px;
  color: #b42318;
  font-size: 12.5px;
}

.compose-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 4px 10px 7px;
}

.toggles {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.compose-upload {
  min-height: 34px;
  padding: 4px 11px;
  border-style: solid;
  border-color: var(--bento-border-strong);
  border-radius: 999px;
  background: #ffffff;
  color: var(--bento-sub);
  font-weight: 400;
}

.compose-upload svg {
  width: 15px;
  height: 15px;
}

.compose-upload:hover:not(:disabled) {
  border-color: var(--bento-accent);
  background: var(--bento-accent-soft);
  color: var(--bento-accent);
}

.toggle {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-height: 34px;
  padding: 4px 11px;
  border: 1px solid var(--bento-border-strong);
  border-radius: 999px;
  background: #ffffff;
  font-size: 13.5px;
  color: var(--bento-sub);
  cursor: pointer;
  transition:
    border-color 180ms var(--bento-ease),
    background-color 180ms var(--bento-ease),
    color 180ms var(--bento-ease);
}

.toggle-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: #d9dbe6;
  transition: background-color 180ms var(--bento-ease);
}

.toggle.is-on {
  border-color: var(--bento-accent);
  background: var(--bento-accent-soft);
  color: var(--bento-accent);
}

.toggle.is-on .toggle-dot {
  background: var(--bento-accent);
}

.send-btn {
  min-width: 78px;
  min-height: 38px;
  padding: 6px 16px;
  border: none;
  border-radius: 999px;
  background: #1951c3;
  font-size: 14px;
  font-weight: 600;
  color: #ffffff;
  cursor: pointer;
  transition: opacity 300ms var(--bento-ease), background-color 300ms var(--bento-ease);
}

.send-btn:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}

.compose-note {
  margin-top: 5px;
  font-size: 12.5px;
  color: var(--bento-mute);
}

/* ---------- 右栏 ---------- */
.asst-search {
  display: flex;
  flex-direction: column;
  flex: 0 0 310px;
  min-width: 0;
  border: 1px solid var(--bento-border);
  border-radius: var(--bento-radius);
  background: var(--bento-surface);
  box-shadow: var(--bento-shadow);
  overflow: hidden;
}

.search-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 12px 14px;
  border-bottom: 1px solid var(--bento-border);
}

.search-title {
  font-size: 14px;
  font-weight: 600;
  color: var(--bento-text);
}

.icon-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 26px;
  height: 26px;
  border: none;
  border-radius: 8px;
  background: transparent;
  cursor: pointer;
}

.icon-btn:hover {
  background: #eef0f5;
}

.mini-ico {
  width: 14px;
  height: 14px;
  fill: none;
  stroke: var(--bento-sub);
  stroke-width: 2;
  stroke-linecap: round;
}

.search-body {
  flex: 1 1 auto;
  overflow-y: auto;
  padding: 10px;
}

.search-meta {
  padding: 2px 4px 8px;
  font-size: 13px;
  color: var(--bento-mute);
}

.search-item {
  position: relative;
  display: block;
  width: 100%;
  margin-bottom: 8px;
  padding: 10px 12px;
  border: 1px solid var(--bento-border);
  border-radius: var(--bento-radius-sm);
  background: #ffffff;
  text-align: left;
  cursor: pointer;
  transition:
    border-color 180ms var(--bento-ease),
    background-color 180ms var(--bento-ease);
}

.search-item:hover {
  border-color: #baccf0;
  background: #fbfbff;
}

.search-item-title {
  font-size: 14px;
  font-weight: 600;
  line-height: 1.6;
  color: var(--bento-text);
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
  /* 右上角角标是 [n]，比纯数字宽，留出避让空间 */
  padding-right: 28px;
}

.search-item-host {
  margin-top: 4px;
  font-size: 12.5px;
  color: var(--bento-accent);
}

.search-item-snippet {
  margin-top: 4px;
  font-size: 13px;
  line-height: 1.7;
  color: var(--bento-mute);
  display: -webkit-box;
  -webkit-line-clamp: 3;
  -webkit-box-orient: vertical;
  overflow: hidden;
}

.search-item-no {
  position: absolute;
  top: 8px;
  right: 10px;
  /* 编号改成 [n] 后变宽，字号也顺势抬一档 */
  font-size: 12px;
  color: var(--bento-mute);
  font-variant-numeric: tabular-nums;
}

.search-hint {
  padding: 18px 12px;
  font-size: 13.5px;
  line-height: 1.8;
  color: var(--bento-mute);
  text-align: center;
}

.search-hint.is-warn {
  color: #d46b08;
}

/* ---------- 响应式：窄屏先收右栏，再收左栏 ---------- */
@media (max-width: 1279px) {
  .asst-search {
    position: absolute;
    right: 24px;
    width: 310px;
    max-height: calc(100% - 40px);
    z-index: 5;
  }
}

@media (max-width: 1023px) {
  .asst-sessions {
    display: none;
  }

  .asst-page.is-chat {
    height: calc(100vh - 120px);
  }
}

@media (max-width: 767px) {
  .bubble {
    max-width: 88%;
  }

  /* 390px 下推荐卡单列铺满，副说明换行不溢出。 */
  .empty-qs {
    flex-direction: column;
    align-items: stretch;
  }

  .empty-q {
    width: 100%;
  }

  /* 输入区：三个开关 + 发送键在 390px 下会互相挤，发送键被压进第二行开关里。
     窄屏改成「输入框加高 → 开关一行 → 发送整行」。 */
  .compose-input {
    min-height: 76px;
    padding: 10px 12px 6px;
    font-size: 14px;
    line-height: 1.6;
  }

  .compose-foot {
    flex-direction: column;
    align-items: stretch;
    gap: 8px;
    padding: 4px 10px 10px;
  }

  .toggles {
    gap: 6px;
  }

  .send-btn {
    width: 100%;
    min-height: 42px;
  }

  .asst-search {
    position: static;
    width: auto;
  }

  /* 标题区的长副标题挤占按钮宽度，会把「查看来源」压成两行圆形；
     给文字块可收缩宽度 + 省略号，按钮保持 nowrap。 */
  .asst-head {
    flex-wrap: nowrap;
  }

  .asst-id {
    flex: 1 1 0;
  }

  .asst-id-text {
    min-width: 0;
  }

  .asst-sub {
    overflow: hidden;
    white-space: nowrap;
    text-overflow: ellipsis;
  }

  .asst-head > .ghost-btn {
    flex: 0 0 auto;
    white-space: nowrap;
  }
}

/* 全量降级：位移与透明度变化都停掉，边框/底色仍保留（与 motion.css 口径一致）。 */
@media (prefers-reduced-motion: reduce) {
  .empty-q,
  .empty-q::before,
  .empty-q::after {
    transition: none !important;
    transform: none !important;
  }
}
</style>
