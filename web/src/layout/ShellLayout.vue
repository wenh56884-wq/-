<template>
  <div class="shell" :class="`role-${role}`">
    <!-- ============ 左侧竖排导航栏：深海墨蓝锚点 ============ -->
    <aside v-if="!isMobile" class="sidebar" aria-label="主导航">
      <router-link class="brand" to="/" aria-label="启航首页">
        <span class="brand-mark">启</span>
        <span class="brand-text">
          <span class="brand-title">启航 · Qihang</span>
          <span class="brand-sub">重庆财经学院</span>
        </span>
      </router-link>

      <div class="role-badge-bar">
        <span class="role-badge-dot" aria-hidden="true" />
        <span class="role-badge-text">{{ roleWorkspaceLabel }}</span>
      </div>

      <nav ref="sideNav" class="side-nav">
        <span
          class="side-indicator"
          :class="{ 'is-on': indicatorOn }"
          :style="{ transform: `translateY(${indicatorY}px)` }"
          aria-hidden="true"
        />
        <router-link
          v-for="item in menus"
          :key="item.path"
          :to="item.path"
          class="side-item"
          :class="{ 'is-active': isActive(item.path) }"
          :title="item.hint"
        >
          <svg class="nav-icon" viewBox="0 0 24 24" aria-hidden="true">
            <path :d="ICONS[item.icon]" />
          </svg>
          <span class="side-label">{{ item.label }}</span>
        </router-link>
      </nav>

      <!-- 本页 AI 问法：保留足够底部留白，避免压住左下角陪伴层 -->
      <div v-if="aiChips.length" class="side-ai">
        <p class="ai-rail-label">
          <span class="ai-rail-dot">AI</span>
          <span class="ai-rail-label-text">本页可以直接问</span>
        </p>
        <button
          v-for="c in aiChips"
          :key="c.q"
          class="ai-rail-item"
          type="button"
          :title="'让 AI 回答：' + c.q"
          @click="askAI(c.q)"
        >
          <span class="ai-q">{{ c.q }}</span>
          <span class="ai-go" aria-hidden="true">↗</span>
        </button>
        <button class="ai-rail-more" type="button" @click="askAI()">打开完整对话…</button>
      </div>
    </aside>

    <!-- ============ 右侧主区：毛玻璃顶栏 + 居中工作画布 ============ -->
    <div class="shell-main">
      <header class="topbar" :class="{ 'is-scrolled': scrolled }">
        <div class="topbar-inner">
          <router-link v-if="isMobile" class="brand brand-compact" to="/" aria-label="启航首页">
            <span class="brand-mark">启</span>
            <span class="brand-title">启航</span>
          </router-link>

          <div v-else class="topbar-title">
            <span class="topbar-role-pill">{{ roleBadgeShort }}</span>
            <h1 class="topbar-title-main">{{ currentLabel }}</h1>
            <p class="topbar-title-sub">{{ currentHint }}</p>
          </div>

          <div class="nav-right">
            <button
              v-if="role !== 'enterprise'"
              class="guide-btn"
              type="button"
              title="重新观看新手指导"
              aria-label="重新观看新手指导"
              @click="replayGuide"
            >
              <svg viewBox="0 0 24 24" aria-hidden="true">
                <path d="M12 3l2.2 5.1L20 9l-4.4 3.8L17 19l-5-3-5 3 1.4-6.2L4 9l5.8-.9L12 3z" />
              </svg>
              <span class="guide-btn-label">新手指导</span>
            </button>

            <el-popover placement="bottom-end" :width="256" trigger="click">
              <template #reference>
                <button class="status-btn" type="button" :title="statusText">
                  <i class="dot" :class="overallDot"></i>
                  <span class="status-text">{{ statusText }}</span>
                </button>
              </template>
              <div class="health-pop">
                <div class="hp-row"><span>MySQL</span><i class="dot" :class="dotClass(health.db)"></i><b>{{ health.db }}</b></div>
                <div class="hp-row"><span>DuckDB</span><i class="dot" :class="dotClass(health.duckdb)"></i><b>{{ health.duckdb }}</b></div>
                <div class="hp-row"><span>大模型</span><i class="dot" :class="health.llm === 'configured' ? 'dot-ok' : 'dot-warn'"></i><b>{{ health.llm === 'configured' ? '已配置' : health.llm }}</b></div>
                <div class="hp-row"><span>上次检测</span><b>{{ ago(health.lastCheckAt) }}</b></div>
                <button class="ghost-btn hp-refresh" type="button" :disabled="health.checking" @click="refresh">
                  {{ health.checking ? '检测中' : '重新检测' }}
                </button>
              </div>
            </el-popover>

            <span class="clock" :title="timeText">{{ shortTime }}</span>

            <el-popover placement="bottom-end" :width="228" trigger="click">
              <template #reference>
                <button class="user-btn" type="button" :title="identityText">
                  <span class="user-avatar">{{ role === 'teacher' ? '教' : role === 'enterprise' ? '企' : '学' }}</span>
                  <span class="user-name">{{ identityText }}</span>
                </button>
              </template>
              <div class="user-pop">
                <p class="user-pop-name">{{ identityText }}</p>
                <p class="user-pop-role">{{ roleWorkspaceLabel }} · 已鉴权</p>
                <button class="logout-btn" type="button" @click="logout">退出登录</button>
              </div>
            </el-popover>

            <button
              v-if="isMobile"
              ref="menuBtn"
              class="icon-btn"
              type="button"
              aria-label="打开导航"
              aria-controls="mobile-nav"
              :aria-expanded="drawer ? 'true' : 'false'"
              @click="drawer = true"
            >
              <span class="hamburger" />
            </button>
          </div>
        </div>
      </header>

      <main class="page-main" :inert="isMobile && drawer ? '' : null">
        <div v-if="isMobile" class="page-head">
          <div class="page-head-top">
            <span class="topbar-role-pill">{{ roleBadgeShort }}</span>
            <h1 class="page-title">{{ currentLabel }}</h1>
          </div>
          <p class="page-sub">{{ currentHint }}</p>
        </div>
        <router-view v-slot="{ Component }">
          <Transition name="qh-page" mode="out-in">
            <component :is="Component" />
          </Transition>
        </router-view>
      </main>
    </div>

    <!-- ============ 移动端抽屉导航 ============ -->
    <template v-if="isMobile">
      <div v-if="drawer" class="scrim" @click="drawer = false" />
      <aside
        id="mobile-nav"
        ref="drawerEl"
        class="nav-drawer"
        :class="{ 'is-open': drawer }"
        role="dialog"
        aria-modal="true"
        aria-label="主导航"
        :inert="drawer ? null : ''"
      >
        <div class="drawer-brand">
          <span class="brand-mark">启</span>
          <div class="brand-text">
            <span class="brand-title">启航</span>
            <span class="brand-sub">{{ roleWorkspaceLabel }}</span>
          </div>
          <button class="drawer-close" type="button" aria-label="关闭导航" @click="drawer = false">×</button>
        </div>
        <nav class="drawer-nav">
          <router-link
            v-for="item in menus"
            :key="item.path"
            :to="item.path"
            class="drawer-item"
            :class="{ 'is-active': isActive(item.path) }"
            @click="drawer = false"
          >
            <svg class="nav-icon" viewBox="0 0 24 24" aria-hidden="true">
              <path :d="ICONS[item.icon]" />
            </svg>
            <span class="drawer-text">
              <span class="drawer-label">{{ item.label }}</span>
              <span class="drawer-hint">{{ item.hint }}</span>
            </span>
          </router-link>
        </nav>

        <div v-if="aiChips.length" class="drawer-ai">
          <p class="drawer-ai-label">
            <span class="ai-rail-dot">AI</span>本页可以直接问
          </p>
          <button
            v-for="c in aiChips"
            :key="c.q"
            class="ai-rail-item"
            type="button"
            @click="askAI(c.q); drawer = false"
          >
            {{ c.q }}
          </button>
        </div>

        <div class="drawer-foot">
          <div class="user-card">
            <span class="user-avatar">{{ role === 'teacher' ? '教' : role === 'enterprise' ? '企' : '学' }}</span>
            <div class="user-meta">
              <div class="user-name">{{ identityText }}</div>
              <div class="user-role">{{ roleWorkspaceLabel }}</div>
            </div>
            <button class="logout-btn" type="button" @click="logout">退出</button>
          </div>
        </div>
      </aside>
    </template>

    <ChatDrawer
      v-model="chatOpen"
      :seed-question="chatSeed"
      @seed-consumed="chatSeed = ''"
    />
    <FreshmanGuide
      :open="guideOpen"
      :role="guideRole"
      replay-target
      @request-open="guideOpen = true"
      @complete="guideOpen = false"
      @skip="guideOpen = false"
    />
    <NotificationCenter v-if="role === 'student'" />
  </div>
</template>

<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { clearSession, currentRole } from '../api/http'
import ChatDrawer from '../components/ChatDrawer.vue'
import FreshmanGuide, { requestGuideReplay } from '../components/FreshmanGuide.vue'
import NotificationCenter from '../components/notifications/NotificationCenter.vue'
import { useAssistant } from '../composables/useAssistant'
import { useClock, useSystemStatus } from '../composables/useSystemStatus'

const ICONS = {
  grid: 'M4 4h7v7H4zM13 4h7v7h-7zM4 13h7v7H4zM13 13h7v7h-7z',
  users: 'M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8M22 21v-2a4 4 0 0 0-3-3.87M16 3.13a4 4 0 0 1 0 7.75',
  chat: 'M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z',
  self: 'M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2M12 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8',
  doc: 'M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8zM14 3v5h5M9 13h6M9 17h4',
  briefcase: 'M20 7H4a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2V9a2 2 0 0 0-2-2zM16 7V5a2 2 0 0 0-2-2h-4a2 2 0 0 0-2 2v2M2 12h20',
  mic: 'M12 2a3 3 0 0 1 3 3v6a3 3 0 0 1-6 0V5a3 3 0 0 1 3-3zM5 11a7 7 0 0 0 14 0M12 18v4M8 22h8',
  graph: 'M5 19a2 2 0 1 0 0-4 2 2 0 0 0 0 4zM19 9a2 2 0 1 0 0-4 2 2 0 0 0 0 4zM12 20a2 2 0 1 0 0-4 2 2 0 0 0 0 4zM7 17l3.5-2M17 9.5l-3.5 8M17.5 8 8 17',
  trend: 'M3 17l6-6 4 4 7-7M17 8h4M17 8v4',
  pulse: 'M22 12h-4l-3 9L9 3l-3 9H2',
  target: 'M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM12 16a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM12 13a1 1 0 1 0 0-2 1 1 0 0 0 0 2z',
  clipboard: 'M9 5H7a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V7a2 2 0 0 0-2-2h-2M9 5a2 2 0 0 0 2 2h2a2 2 0 0 0 2-2M9 5a2 2 0 0 1 2-2h2a2 2 0 0 1 2 2M9 14l2 2 4-4',
  search: 'M11 19a8 8 0 1 0 0-16 8 8 0 0 0 0 16zM21 21l-4.35-4.35M11 3a8 8 0 0 1 0 16M3 11h16M11 3c2.5 2 2.5 14 0 16M11 3c-2.5 2-2.5 14 0 16'
}

const MOBILE_QUERY = '(max-width: 1023px)'

const { health, refresh } = useSystemStatus()
const { timeText, ago } = useClock()
const shortTime = computed(() => (timeText.value ? timeText.value.slice(11, 16) : ''))
const router = useRouter()
const route = useRoute()
const role = currentRole()

const roleWorkspaceLabel = computed(() =>
  role === 'teacher' ? '教师驾驶舱' : role === 'enterprise' ? '企业协同端' : '学生生涯端'
)
const roleBadgeShort = computed(() =>
  role === 'teacher' ? '教师端' : role === 'enterprise' ? '企业 B2B' : '学生端'
)

const MENUS = {
  teacher: [
    { path: '/teacher', label: '学生', hint: '班级总览 · 学生档案 · 全班成绩', icon: 'users' },
    { path: '/teacher/assistant', label: 'AI 助手', hint: '联网搜索 + 深度思考', icon: 'chat' },
    { path: '/teacher/agent-quality', label: '智能体质量', hint: '回查 / 降级 / 能力自检', icon: 'trend' },
    { path: '/teacher/career', label: '生涯规划', hint: '十域数据全景档案', icon: 'target' },
    { path: '/teacher/campus', label: '校园洞察', hint: '图书馆 / 消费 / 考勤 / 活动', icon: 'pulse' },
    { path: '/teacher/opportunity', label: '机会库', hint: '企业岗位 + 招考公告', icon: 'briefcase' },
    { path: '/teacher/approvals', label: '工作流审批', hint: '人工审核执行申请', icon: 'doc' },
    { path: '/teacher/kg', label: '知识图谱', hint: '专业-课程-岗位-技能', icon: 'graph' },
    { path: '/teacher/innovation', label: '创新全景', hint: '证据链 · 数据溯源 · 师生闭环', icon: 'grid' }
  ],
  student: [
    { path: '/student', label: '我的画像', hint: '预警 + 岗位推荐', icon: 'self' },
    { path: '/student/assistant', label: 'AI 助手', hint: '联网搜索 + 深度思考', icon: 'chat' },
    { path: '/student/academic', label: '学业', hint: '成绩明细 · 学业预测 · 选课建议', icon: 'doc' },
    { path: '/student/opportunity', label: '机会库', hint: '企业岗位 + 招考公告', icon: 'briefcase' },
    { path: '/student/plan', label: '生涯规划', hint: '报考分析 + 职业测评', icon: 'target' },
    { path: '/student/interview', label: '模拟面试', hint: '实战演练 + 复盘实验室', icon: 'mic' },
    { path: '/student/kg', label: '知识图谱', hint: '专业-课程-岗位-技能', icon: 'graph' },
    { path: '/student/campus', label: '校园洞察', hint: '校园行为五域洞察', icon: 'pulse' },
    { path: '/student/innovation', label: '创新全景', hint: '证据链 · 数据溯源 · 师生闭环', icon: 'grid' }
  ],
  enterprise: [
    { path: '/enterprise', label: '工作台', hint: '岗位总数 · 进行中 · 已关闭', icon: 'grid' },
    { path: '/enterprise/jobs', label: '岗位管理', hint: 'JD 解析 · 发布岗位', icon: 'briefcase' },
    { path: '/enterprise/talent', label: '按岗找人', hint: '授权池候选人排名', icon: 'search' }
  ]
}

const menus = computed(() => MENUS[role] || MENUS.student)
const drawer = ref(false)
const menuBtn = ref(null)
const drawerEl = ref(null)
const { open: chatOpen, seed: chatSeed, ask } = useAssistant()

const guideOpen = ref(false)
const guideRole = computed(() => (role === 'enterprise' ? 'student' : role === 'teacher' ? 'teacher' : 'student'))

function replayGuide() {
  requestGuideReplay(guideRole.value)
}

const PAGE_AI = {
  'teacher-students-hub': [
    { q: 'AI2301 这学期整体情况怎么样' },
    { q: 'AI2301 班的预警名单有哪些人' },
    { q: '查一个学生的四维画像' }
  ],
  'teacher-career': [
    { q: '按班级查看全班的生涯规划档案' },
    { q: 'AI2301 就业方向的学生有哪些，岗位匹配如何' }
  ],
  'teacher-campus': [
    { q: 'AI2301 哪些学生校园投入偏低，原因是什么' },
    { q: 'AI2301 的图书馆到馆和考勤整体情况怎么样' }
  ],
  'teacher-opportunity': [
    { q: 'AI2301 和岗位要求的差距在哪' },
    { q: '联网查一下最新的公开招聘信息' }
  ],
  'teacher-approvals': [{ q: '帮我跑一遍班级周报' }],
  'teacher-kg': [{ q: '学业预警管理办法里红色预警怎么定' }],
  'student-home': [
    { q: '我这学期的学业预警情况怎么样' },
    { q: '有哪些岗位适合我？为什么？' }
  ],
  'student-academic': [
    { q: '我这学期有什么挂科风险' },
    { q: '我选什么课能补技能缺口' }
  ],
  'student-opportunity': [
    { q: '有哪些岗位适合我？为什么？' },
    { q: '2027 国考职位表里有哪些计算机类岗位' }
  ],
  'student-plan': [
    { q: '根据我的成绩，我适合考公还是考研' },
    { q: '考公、考编、考研分别要准备多少学时' }
  ],
  'student-interview': [{ q: '帮我跑一遍求职体检' }],
  'student-kg': [{ q: '学籍与学分管理规定有哪些重点' }],
  'student-campus': [
    { q: '我的学习投入分是怎么算出来的' },
    { q: '我这学期的到馆和出勤情况怎么样' }
  ]
}

const aiChips = computed(() => PAGE_AI[route.name] || [])

function askAI(question) {
  ask(question)
}

const isMobile = ref(false)
const scrolled = ref(false)
let media = null

const sideNav = ref(null)
const indicatorY = ref(0)
const indicatorOn = ref(false)

function syncIndicator() {
  const nav = sideNav.value
  const active = nav?.querySelector('.side-item.is-active')
  if (!active) {
    indicatorOn.value = false
    return
  }
  indicatorY.value = active.offsetTop + active.offsetHeight / 2 - 11
  indicatorOn.value = true
}

watch(() => route.path, async () => {
  await nextTick()
  syncIndicator()
})

watch(isMobile, async (mobile) => {
  if (!mobile) {
    await nextTick()
    syncIndicator()
  }
})

const currentItem = computed(() => {
  const hits = menus.value.filter(
    (item) => route.path === item.path || route.path.startsWith(`${item.path}/`)
  )
  if (!hits.length) {
    return {
      label: route.meta?.title || '控制台',
      hint: roleWorkspaceLabel.value
    }
  }
  return hits.reduce((best, cur) => (cur.path.length > best.path.length ? cur : best))
})
const currentLabel = computed(() => route.meta?.title || currentItem.value?.label || '')
const currentHint = computed(() => currentItem.value?.hint || '')

function isActive(path) {
  if (route.path === path) return true
  if (!route.path.startsWith(`${path}/`)) return false
  return !menus.value.some(
    (item) =>
      item.path !== path &&
      item.path.length > path.length &&
      (route.path === item.path || route.path.startsWith(`${item.path}/`))
  )
}

function syncViewport(event) {
  isMobile.value = event.matches
  if (!event.matches) drawer.value = false
}

function onScroll() {
  scrolled.value = window.scrollY > 4
}

function onKeydown(event) {
  if (event.key === 'Escape' && drawer.value) drawer.value = false
}

watch(drawer, async (open) => {
  document.body.style.overflow = open ? 'hidden' : ''
  document.body.classList.toggle('nav-open', open)
  await nextTick()
  if (open) {
    drawerEl.value?.querySelector('.drawer-item')?.focus()
  } else if (isMobile.value) {
    menuBtn.value?.focus?.()
  }
})

const identityText = computed(() => {
  if (role === 'teacher') {
    const tenant = localStorage.getItem('qh_tenant_id')
    return tenant ? `教师 · ${tenant}校` : '教师'
  }
  if (role === 'enterprise') {
    const eid = localStorage.getItem('qh_enterprise_id')
    return eid ? `企业 #${eid}` : '企业'
  }
  return localStorage.getItem('qh_student_no') || '学生'
})

const statusText = computed(() => {
  const map = { ok: '服务正常', degraded: '部分降级', down: '服务不可达', checking: '检测中' }
  return map[health.status] || health.status
})

function dotClass(state) {
  if (state === 'ok') return 'dot-ok'
  if (state === 'down') return 'dot-bad'
  return 'dot-warn'
}

const overallDot = computed(() => {
  const states = [health.db, health.duckdb, health.llm === 'configured' ? 'ok' : 'warn']
  if (states.every((s) => s === 'ok')) return 'dot-ok'
  if (states.some((s) => s === 'down')) return 'dot-bad'
  return 'dot-warn'
})

function logout() {
  clearSession()
  router.push('/login')
}

onMounted(() => {
  media = window.matchMedia(MOBILE_QUERY)
  isMobile.value = media.matches
  media.addEventListener('change', syncViewport)
  window.addEventListener('scroll', onScroll, { passive: true })
  window.addEventListener('keydown', onKeydown)
  onScroll()
  nextTick(syncIndicator)
  if (route.query.tour === '1') replayGuide()
})

onBeforeUnmount(() => {
  media?.removeEventListener('change', syncViewport)
  window.removeEventListener('scroll', onScroll)
  window.removeEventListener('keydown', onKeydown)
  document.body.style.overflow = ''
  document.body.classList.remove('nav-open')
})
</script>

<style scoped>
.shell {
  min-height: 100vh;
  display: grid;
  grid-template-columns: 244px minmax(0, 1fr);
  align-items: start;
}

/* ---------- 左侧深海墨蓝侧栏 ---------- */
.sidebar {
  position: sticky;
  top: 0;
  height: 100vh;
  display: flex;
  flex-direction: column;
  padding: 18px 14px;
  background: linear-gradient(180deg, #0f172a 0%, #131e33 55%, #0e1627 100%);
  border-right: 1px solid rgba(255, 255, 255, 0.08);
  overflow-y: auto;
  scrollbar-width: thin;
  scrollbar-color: rgba(255, 255, 255, 0.16) transparent;
}

.brand {
  display: inline-flex;
  align-items: center;
  gap: 10px;
  padding: 2px 4px;
  text-decoration: none;
}

.brand-mark {
  position: relative;
  overflow: hidden;
  width: 34px;
  height: 34px;
  flex: 0 0 34px;
  border-radius: 10px;
  background: linear-gradient(145deg, #2563eb 0%, #1951c3 55%, #0d9488 125%);
  color: #fff;
  font-size: 16px;
  font-weight: 700;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  box-shadow: 0 6px 16px rgba(25, 81, 195, 0.36), inset 0 1px 0 rgba(255, 255, 255, 0.35);
}

.brand-text {
  display: flex;
  flex-direction: column;
  line-height: 1.2;
  min-width: 0;
}

.brand-title {
  font-size: 15px;
  font-weight: 700;
  letter-spacing: -0.01em;
  color: #f8fafc;
  white-space: nowrap;
}

.brand-sub {
  font-size: 11px;
  color: #94a3b8;
  white-space: nowrap;
}

.role-badge-bar {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  margin-top: 14px;
  padding: 6px 10px;
  border-radius: 9px;
  background: rgba(255, 255, 255, 0.055);
  border: 1px solid rgba(255, 255, 255, 0.07);
}

.role-badge-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: #38bdf8;
  box-shadow: 0 0 8px rgba(56, 189, 248, 0.7);
}

.role-student .role-badge-dot {
  background: #2dd4bf;
  box-shadow: 0 0 8px rgba(45, 212, 191, 0.7);
}

.role-enterprise .role-badge-dot {
  background: #fbbf24;
  box-shadow: 0 0 8px rgba(251, 191, 36, 0.7);
}

.role-badge-text {
  font-size: 12px;
  font-weight: 600;
  color: #e2e8f0;
  letter-spacing: 0.02em;
}

.side-nav {
  position: relative;
  display: flex;
  flex-direction: column;
  gap: 3px;
  margin-top: 14px;
}

.side-indicator {
  position: absolute;
  left: -8px;
  top: 0;
  width: 3px;
  height: 22px;
  border-radius: 999px;
  background: #60a5fa;
  opacity: 0;
  transition: transform 280ms cubic-bezier(0.22, 1, 0.36, 1), opacity 180ms ease;
  pointer-events: none;
}

.role-student .side-indicator { background: #2dd4bf; }
.role-enterprise .side-indicator { background: #fbbf24; }
.side-indicator.is-on { opacity: 1; }

.side-item {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 9px 11px;
  border-radius: 10px;
  font-size: 14px;
  font-weight: 500;
  color: #94a3b8;
  text-decoration: none;
  white-space: nowrap;
  transition: background-color 150ms ease, color 150ms ease;
}

.side-item:hover {
  background: rgba(255, 255, 255, 0.07);
  color: #f8fafc;
}

.side-item.is-active {
  background: linear-gradient(90deg, rgba(37, 99, 235, 0.28) 0%, rgba(37, 99, 235, 0.12) 100%);
  color: #ffffff;
  font-weight: 600;
  box-shadow: inset 0 0 0 1px rgba(96, 165, 250, 0.24);
}

.nav-icon {
  width: 17px;
  height: 17px;
  flex: 0 0 17px;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.75;
  stroke-linecap: round;
  stroke-linejoin: round;
  opacity: 0.85;
}

.side-item.is-active .nav-icon {
  opacity: 1;
}

/* ---------- AI 问法条 ---------- */
.side-ai {
  display: flex;
  flex-direction: column;
  gap: 7px;
  margin-top: 16px;
  padding: 14px 4px 12px;
  border-top: 1px solid rgba(255, 255, 255, 0.09);
}

.ai-rail-label {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  margin: 0 0 2px;
  font-size: 12px;
  font-weight: 600;
  color: #93c5fd;
}

.ai-rail-dot {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 18px;
  height: 18px;
  border-radius: 5px;
  background: linear-gradient(135deg, #2563eb, #0d9488);
  color: #fff;
  font-family: var(--cf-font-mono);
  font-size: 9.5px;
  font-weight: 700;
}

.ai-rail-item {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 8px;
  border: 1px solid rgba(255, 255, 255, 0.09);
  background: rgba(255, 255, 255, 0.045);
  color: #cbd5e1;
  border-radius: 10px;
  padding: 8px 10px;
  font-size: 12.5px;
  font-family: inherit;
  line-height: 1.45;
  text-align: left;
  white-space: normal;
  word-break: break-word;
  cursor: pointer;
  transition: background-color 160ms ease, border-color 160ms ease, color 160ms ease;
}

.ai-rail-item:hover {
  background: rgba(37, 99, 235, 0.35);
  border-color: rgba(96, 165, 250, 0.45);
  color: #ffffff;
}

.ai-go {
  flex: 0 0 auto;
  font-size: 12px;
  opacity: 0.6;
}

.ai-rail-more {
  align-self: flex-start;
  border: 0;
  background: none;
  color: #93c5fd;
  font-size: 12px;
  font-family: inherit;
  padding: 4px 2px;
  cursor: pointer;
}

.ai-rail-more:hover {
  text-decoration: underline;
}

/* ---------- 右侧主区 + 顶栏 ---------- */
.shell-main {
  display: flex;
  flex-direction: column;
  min-width: 0;
  min-height: 100vh;
}

.topbar {
  position: sticky;
  top: 0;
  z-index: 30;
  flex: 0 0 var(--qh-topbar-h, 64px);
  height: var(--qh-topbar-h, 64px);
  background: rgba(243, 245, 249, 0.84);
  backdrop-filter: saturate(180%) blur(16px);
  -webkit-backdrop-filter: saturate(180%) blur(16px);
  border-bottom: 1px solid var(--qh-border, #e2e8f0);
  transition: box-shadow 200ms ease, background-color 200ms ease;
}

.topbar.is-scrolled {
  background: rgba(255, 255, 255, 0.88);
  box-shadow: 0 6px 24px -12px rgba(15, 23, 42, 0.14);
}

.topbar-inner {
  height: 100%;
  width: min(1680px, calc(100% - 48px));
  margin: 0 auto;
  padding: 0 24px;
  display: flex;
  align-items: center;
  gap: 14px;
}

.topbar-title {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
}

.topbar-role-pill {
  flex: 0 0 auto;
  padding: 2px 9px;
  border-radius: 999px;
  background: var(--qh-primary-soft, #eaf0ff);
  color: var(--qh-primary-deep, #133e99);
  font-family: var(--cf-font-mono);
  font-size: 11px;
  font-weight: 650;
}

.role-student .topbar-role-pill {
  background: #e6f7f5;
  color: #0f766e;
}

.role-enterprise .topbar-role-pill {
  background: #fef6e6;
  color: #b45309;
}

.topbar-title-main {
  margin: 0;
  font-size: 20px;
  font-weight: 700;
  letter-spacing: -0.02em;
  color: var(--qh-text, #0f172a);
  white-space: nowrap;
}

.topbar-title-sub {
  margin: 0;
  font-size: 13px;
  color: var(--qh-text-mute, #64748b);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.nav-right {
  display: flex;
  align-items: center;
  gap: 8px;
  flex: 0 0 auto;
  margin-left: auto;
}

.status-btn,
.guide-btn,
.user-btn,
.icon-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-height: 38px;
  padding: 0 12px;
  border: 1px solid var(--qh-border, #e2e8f0);
  border-radius: 999px;
  background: #ffffff;
  color: var(--qh-text-sub, #475569);
  font-family: inherit;
  font-size: 12.5px;
  font-weight: 550;
  cursor: pointer;
  box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04);
  transition: border-color 150ms ease, color 150ms ease, background-color 150ms ease;
}

.status-btn:hover,
.guide-btn:hover,
.user-btn:hover,
.icon-btn:hover {
  border-color: #b8c7e0;
  color: var(--qh-primary, #1951c3);
}

.guide-btn svg {
  width: 14px;
  height: 14px;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.8;
}

.clock {
  padding: 0 4px;
  font-family: var(--cf-font-mono);
  font-variant-numeric: tabular-nums;
  font-size: 12px;
  color: var(--qh-text-mute, #64748b);
  white-space: nowrap;
}

.user-btn {
  padding: 3px 12px 3px 4px;
  color: var(--qh-text, #0f172a);
}

.user-avatar {
  width: 28px;
  height: 28px;
  flex: 0 0 28px;
  border-radius: 50%;
  background: linear-gradient(145deg, #dbeafe, #e0e7ff);
  color: #1e40af;
  font-size: 12px;
  font-weight: 700;
  display: inline-flex;
  align-items: center;
  justify-content: center;
}

.user-name {
  max-width: 130px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.user-pop {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.user-pop-name {
  margin: 0;
  font-size: 13.5px;
  font-weight: 650;
  color: var(--qh-text, #0f172a);
}

.user-pop-role {
  margin: 0 0 10px;
  font-size: 12px;
  color: var(--qh-text-mute, #64748b);
}

.logout-btn {
  border: 0;
  border-radius: 8px;
  padding: 7px 12px;
  background: #f1f5f9;
  color: #334155;
  font-size: 12.5px;
  font-weight: 600;
  font-family: inherit;
  cursor: pointer;
  transition: background-color 150ms ease, color 150ms ease;
}

.logout-btn:hover {
  background: #fef2f2;
  color: #dc2626;
}

.health-pop {
  display: flex;
  flex-direction: column;
  gap: 8px;
  font-size: 12.5px;
  color: var(--qh-text-sub, #475569);
}

.hp-row {
  display: flex;
  align-items: center;
  gap: 8px;
}

.hp-row span {
  width: 64px;
  color: var(--qh-text-mute, #64748b);
}

.hp-row b {
  color: var(--qh-text, #0f172a);
  font-weight: 600;
  margin-left: auto;
  font-family: var(--cf-font-mono);
  font-size: 12px;
}

.hp-refresh {
  margin-top: 4px;
  align-self: flex-end;
}

.ghost-btn {
  border: 1px solid var(--qh-border, #e2e8f0);
  border-radius: 999px;
  background: #ffffff;
  color: var(--qh-text-sub, #475569);
  font-size: 12px;
  font-family: inherit;
  padding: 5px 12px;
  cursor: pointer;
}

.ghost-btn:hover:not(:disabled) {
  border-color: var(--qh-primary, #1951c3);
  color: var(--qh-primary, #1951c3);
}

.dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  display: inline-block;
  background: var(--qh-border-strong, #cbd5e1);
  flex: 0 0 7px;
}

.dot-ok { background: var(--qh-teal, #0d9488); }
.dot-warn { background: var(--qh-orange, #d97706); }
.dot-bad { background: var(--qh-red, #dc2626); }

/* ---------- 内容区 ---------- */
.page-main {
  width: min(1680px, calc(100% - 48px));
  min-width: 0;
  margin: 0 auto;
  isolation: isolate;
}

.page-main > :not(.bento-page):not(.page-head):not(.hub-page) {
  padding: 24px;
}

.page-head {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: 14px 16px 0;
}

.page-head-top {
  display: flex;
  align-items: center;
  gap: 8px;
}

.page-title {
  margin: 0;
  font-size: 18px;
  font-weight: 700;
  color: var(--qh-text, #0f172a);
}

.page-sub {
  margin: 0;
  font-size: 12.5px;
  color: var(--qh-text-mute, #64748b);
}

.icon-btn {
  width: 40px;
  height: 40px;
  padding: 0;
  border-radius: 11px;
  justify-content: center;
}

.hamburger,
.hamburger::before,
.hamburger::after {
  display: block;
  width: 16px;
  height: 1.6px;
  background: var(--qh-text-sub, #475569);
  content: '';
  position: relative;
}

.hamburger::before { position: absolute; top: -5px; }
.hamburger::after { position: absolute; top: 5px; }

/* ---------- 移动端导航抽屉 ---------- */
.scrim {
  position: fixed;
  inset: 0;
  z-index: 44;
  background: rgba(15, 23, 42, 0.5);
  backdrop-filter: blur(2px);
}

.nav-drawer {
  position: fixed;
  inset: 0 auto 0 0;
  z-index: 45;
  width: min(312px, 86vw);
  display: flex;
  flex-direction: column;
  background: linear-gradient(180deg, #0f172a 0%, #131e33 100%);
  border-right: 1px solid rgba(255, 255, 255, 0.08);
  box-shadow: 0 16px 44px rgba(15, 23, 42, 0.36);
  transform: translateX(-100%);
  transition: transform 220ms cubic-bezier(0.22, 1, 0.36, 1);
}

.nav-drawer.is-open {
  transform: translateX(0);
}

.drawer-brand {
  position: relative;
  height: 60px;
  flex: 0 0 60px;
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 0 56px 0 16px;
  border-bottom: 1px solid rgba(255, 255, 255, 0.08);
}

.drawer-close {
  position: absolute;
  top: 50%;
  right: 10px;
  transform: translateY(-50%);
  width: 40px;
  height: 40px;
  border: 1px solid rgba(255, 255, 255, 0.14);
  border-radius: 10px;
  background: rgba(255, 255, 255, 0.06);
  color: #cbd5e1;
  font-size: 20px;
  cursor: pointer;
}

.drawer-nav {
  flex: 1 1 auto;
  overflow-y: auto;
  padding: 12px 10px;
}

.drawer-item {
  display: flex;
  align-items: center;
  gap: 11px;
  padding: 10px 12px;
  margin: 2px 0;
  border-radius: 10px;
  color: #94a3b8;
  text-decoration: none;
}

.drawer-item.is-active {
  background: rgba(37, 99, 235, 0.28);
  color: #ffffff;
  font-weight: 600;
}

.drawer-text {
  display: flex;
  flex-direction: column;
  min-width: 0;
}

.drawer-label { font-size: 14.5px; }
.drawer-hint { font-size: 11.5px; color: #64748b; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.drawer-item.is-active .drawer-hint { color: #cbd5e1; }

.drawer-ai {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 12px;
  border-top: 1px solid rgba(255, 255, 255, 0.08);
}

.drawer-ai-label {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  margin: 0;
  font-size: 12px;
  font-weight: 600;
  color: #93c5fd;
}

.drawer-foot {
  padding: 12px;
  border-top: 1px solid rgba(255, 255, 255, 0.08);
}

.user-card {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 10px 12px;
  background: rgba(255, 255, 255, 0.06);
  border: 1px solid rgba(255, 255, 255, 0.08);
  border-radius: 12px;
  color: #f8fafc;
}

.user-meta { min-width: 0; flex: 1 1 auto; }
.user-role { font-size: 11.5px; color: #94a3b8; }

.chat-drawer :deep(.el-drawer__body) {
  padding: 0;
}

@media (min-width: 1800px) {
  .topbar-inner,
  .page-main {
    width: min(1920px, calc(100% - 64px));
  }
}

@media (max-width: 1180px) {
  .shell {
    grid-template-columns: 212px minmax(0, 1fr);
  }

  .guide-btn-label,
  .topbar-inner .clock,
  .topbar-inner .status-text,
  .topbar-inner .user-name,
  .topbar-title-sub {
    display: none;
  }

  .user-btn { padding: 3px; }
}

@media (max-width: 1023px) {
  .shell { display: block; }
  .topbar {
    height: 56px;
    flex-basis: 56px;
  }
  .topbar-inner {
    width: 100%;
    padding: 0 14px;
  }
  .brand-compact .brand-mark { width: 28px; height: 28px; flex-basis: 28px; font-size: 13px; }
  .brand-compact .brand-title { color: #0f172a; font-size: 15px; }
  .page-main {
    width: 100%;
    padding-bottom: 96px;
  }
  .status-btn { display: none; }
}

@media (prefers-reduced-motion: reduce) {
  .side-item,
  .ai-rail-item,
  .nav-drawer,
  .topbar,
  .side-indicator {
    transition: none !important;
  }
}
</style>
