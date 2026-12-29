<template>
  <div class="login-shell" :class="[{ 'is-leaving': leaving }, `tone-${form.role}`]">
    <!-- 左：两江启航叙事场景 -->
    <section class="login-hero" aria-label="重庆财经学院启航系统介绍">
      <LoginScene />

      <div class="login-hero__inner">
        <header class="brand-lockup">
          <span class="brand-mark">启</span>
          <div class="brand-lockup__text">
            <span class="brand-name">启航 · Qihang</span>
            <span class="brand-school">重庆财经学院 · 生涯与岗位匹配系统</span>
          </div>
        </header>

        <div class="hero-copy">
          <div class="hero-kicker">
            <span class="kicker-dot" aria-hidden="true" />
            <span>DETERMINISTIC ENGINE · MULTI-AGENT</span>
          </div>
          <h1 class="hero-title">把山城的起伏，<br />走成你的上升曲线。</h1>
          <p class="hero-sub">
            教师看见班级的下一步，学生看见自己的下一站，企业看见学校授权的匹配人才。
            所有数值由确定性引擎算出，AI 只负责把结论说清楚。
          </p>

          <div class="hero-actions">
            <button class="enter-btn" type="button" @click="focusLogin">
              开始登录
              <svg class="enter-arw" viewBox="0 0 12 10" fill="none" aria-hidden="true">
                <path
                  d="M0.8 5h10M7.1 1.4 10.9 5l-3.8 3.6"
                  stroke="currentColor"
                  stroke-width="1.4"
                  stroke-linecap="round"
                  stroke-linejoin="round"
                />
              </svg>
            </button>
            <a
              class="role-shortcut"
              href="/login?role=teacher"
              @click.prevent="goRole('teacher')"
            >
              教师入口
            </a>
            <a
              class="role-shortcut"
              href="/login?role=enterprise"
              @click.prevent="goRole('enterprise')"
            >
              企业入口
            </a>
          </div>

          <div class="hero-pillars" aria-label="系统特性">
            <div class="pillar-item">
              <b>确定性引擎</b>
              <span>分数与排名可追溯复算</span>
            </div>
            <div class="pillar-item">
              <b>多智能体协同</b>
              <span>Critic 回查严守数字边界</span>
            </div>
            <div class="pillar-item">
              <b>数据层隔离</b>
              <span>三端权限由登录态注入</span>
            </div>
          </div>
        </div>

        <footer class="hero-foot">
          <span>重庆财经学院 · 启航</span>
          <span>学业预警 · 岗位匹配 · 校企协同</span>
        </footer>
      </div>
    </section>

    <!-- 右：精密航图登录控制台 -->
    <section ref="formPanelRef" class="login-panel" aria-label="登录">
      <div class="login-card">
        <div class="panel-head">
          <div>
            <p class="panel-eyebrow">WORKSPACE ACCESS</p>
            <h2 class="panel-title">进入启航工作台</h2>
            <p class="panel-sub">选择你的身份视图，使用对应账号登录</p>
          </div>
          <span class="panel-badge"><i />JWT 鉴权</span>
        </div>

        <!-- 触感角色切换卡 -->
        <div class="role-cards" role="radiogroup" aria-label="登录身份">
          <button
            v-for="item in ROLE_OPTIONS"
            :key="item.value"
            type="button"
            class="role-card"
            :class="{ 'is-active': form.role === item.value }"
            role="radio"
            :aria-checked="form.role === item.value"
            @click="selectRole(item.value)"
          >
            <span class="role-card__tag">{{ item.badge }}</span>
            <strong class="role-card__name">{{ item.label }}</strong>
            <span class="role-card__desc">{{ item.desc }}</span>
          </button>
        </div>

        <el-form label-position="top" class="login-form" @submit.prevent="onLogin">
          <el-form-item :label="roleLabel" :error="errors.account">
            <el-input
              ref="accountRef"
              v-model="form.account"
              size="large"
              autocomplete="username"
              :placeholder="accountPlaceholder"
              @input="errors.account = ''; loginError = ''"
            />
          </el-form-item>

          <el-form-item label="口令" :error="errors.password">
            <el-input
              v-model="form.password"
              size="large"
              type="password"
              show-password
              autocomplete="current-password"
              placeholder="请输入登录口令"
              @input="errors.password = ''; loginError = ''"
              @keyup.enter="onLogin"
            />
          </el-form-item>

          <p v-if="loginError" class="login-error" role="alert">{{ loginError }}</p>

          <el-button class="login-btn" :loading="loading" @click="onLogin">
            {{ loading ? '正在验证身份…' : `进入${currentRoleLabel}` }}
          </el-button>
        </el-form>

        <p class="role-hint">
          快捷直达：<code>/login?role=teacher</code> · <code>/login?role=enterprise</code>
        </p>
      </div>

      <p class="panel-foot">本地开发部署模式 · 数据由确定性引擎实时计算</p>
      <p class="login-live" role="status" aria-live="polite">{{ liveMessage }}</p>
    </section>
  </div>
</template>

<script setup>
import { computed, nextTick, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus/es/components/message/index.mjs'

import http, { errorMessage, saveSession } from '../api/http'
import LoginScene from '../components/brand/LoginScene.vue'

const ROLE_OPTIONS = [
  { value: 'teacher', label: '教师端', badge: '教', desc: '班级预警与画像' },
  { value: 'student', label: '学生端', badge: '学', desc: '生涯规划与推荐' },
  { value: 'enterprise', label: '企业端', badge: '企', desc: '岗位与授权找人' }
]

const form = reactive({
  role: 'teacher',
  account: '',
  password: ''
})
const errors = reactive({ account: '', password: '' })
const loading = ref(false)
const leaving = ref(false)
const loginError = ref('')
const liveMessage = ref('')
const router = useRouter()
const route = useRoute()
const accountRef = ref(null)
const formPanelRef = ref(null)

watch(
  () => route.query.role,
  (val) => {
    if (val === 'teacher' || val === 'student' || val === 'enterprise') form.role = val
    loginError.value = ''
  },
  { immediate: true }
)

const currentRoleLabel = computed(
  () => ROLE_OPTIONS.find((item) => item.value === form.role)?.label || '工作台'
)
const roleLabel = computed(() =>
  form.role === 'teacher' ? '教师工号' : form.role === 'enterprise' ? '企业账号' : '学生学号'
)
const accountPlaceholder = computed(() =>
  form.role === 'teacher' ? '请输入教师工号' : form.role === 'enterprise' ? '请输入企业账号' : '请输入学生学号'
)

function selectRole(role) {
  form.role = role
  errors.account = ''
  loginError.value = ''
}

function focusLogin() {
  if (window.innerWidth < 900) {
    formPanelRef.value?.scrollIntoView({ behavior: 'smooth', block: 'start' })
  }
  nextTick(() => {
    accountRef.value?.focus?.({ preventScroll: window.innerWidth < 900 })
  })
}

function goRole(role) {
  selectRole(role)
  focusLogin()
}

function prefetchWorkbench() {
  const run = () => {
    import('../layout/ShellLayout.vue')
    import('../views/StudentHome.vue')
    import('../views/TeacherDashboard.vue')
  }
  if ('requestIdleCallback' in window) window.requestIdleCallback(run, { timeout: 4000 })
  else setTimeout(run, 1500)
}

onMounted(prefetchWorkbench)

async function onLogin() {
  if (loading.value) return
  loginError.value = ''
  errors.account = form.account.trim() ? '' : `请填写${roleLabel.value}`
  errors.password = form.password ? '' : '请填写登录口令'
  if (errors.account || errors.password) {
    liveMessage.value = errors.account || errors.password
    ElMessage.warning('请完善账号与口令')
    return
  }
  loading.value = true
  try {
    const { data } = await http.post('/auth/login', {
      role: form.role,
      account: form.account.trim(),
      password: form.password
    })
    saveSession(data.role, data.access_token, {
      student_no: data.student_no,
      tenant_id: data.tenant_id,
      enterprise_id: data.enterprise_id
    })
    form.password = ''
    const target = data.role === 'teacher' ? '/teacher' : data.role === 'enterprise' ? '/enterprise' : '/student'
    liveMessage.value = '登录成功，正在进入工作台'
    ElMessage.success(`登录成功：${currentRoleLabel.value}`)
    leaving.value = true
    router.push(typeof route.query.redirect === 'string' ? route.query.redirect : target)
  } catch (err) {
    loginError.value = errorMessage(err, '登录失败，请检查账号与口令后重试')
    liveMessage.value = loginError.value
  } finally {
    loading.value = false
  }
}
</script>

<style scoped>
.login-shell {
  display: grid;
  grid-template-columns: minmax(0, 1.42fr) minmax(440px, 0.96fr);
  min-height: 100vh;
  min-height: 100svh;
  background: #06171d;
  transition: opacity 280ms var(--qh-ease);
}

.login-shell.is-leaving {
  opacity: 0;
}

/* ---------- 左侧叙事场景 ---------- */
.login-hero {
  position: relative;
  min-height: 100vh;
  min-height: 100svh;
  overflow: hidden;
  isolation: isolate;
}

.login-hero__inner {
  position: absolute;
  inset: 0;
  z-index: 2;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  gap: 24px;
  padding: clamp(28px, 4.4vw, 56px);
  pointer-events: none;
}

.brand-lockup {
  display: inline-flex;
  align-items: center;
  gap: 12px;
  align-self: flex-start;
  animation: login-rise 0.65s cubic-bezier(0.22, 0.61, 0.36, 1) 0.08s both;
}

.brand-mark {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 42px;
  height: 42px;
  flex: 0 0 42px;
  border-radius: 12px;
  background: linear-gradient(145deg, #2563eb 0%, #1951c3 55%, #0d9488 120%);
  color: #fff;
  font-size: 20px;
  font-weight: 700;
  box-shadow: 0 10px 24px rgba(15, 23, 42, 0.45), inset 0 1px 0 rgba(255, 255, 255, 0.38);
}

.brand-lockup__text {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.brand-name {
  color: #f8fafc;
  font-size: 18px;
  font-weight: 700;
  letter-spacing: 0.02em;
}

.brand-school {
  color: rgba(226, 244, 242, 0.68);
  font-size: 12px;
  letter-spacing: 0.04em;
}

.hero-copy {
  max-width: 610px;
  margin-top: auto;
}

.hero-kicker {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 14px;
  padding: 5px 12px;
  border-radius: 999px;
  border: 1px solid rgba(111, 201, 193, 0.25);
  background: rgba(6, 23, 29, 0.55);
  color: #9ceae2;
  font-family: var(--cf-font-mono);
  font-size: 11px;
  font-weight: 600;
  letter-spacing: 0.08em;
  animation: login-rise 0.6s ease 0.16s both;
}

.kicker-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: #2dd4bf;
  box-shadow: 0 0 10px rgba(45, 212, 191, 0.8);
}

.hero-title {
  margin: 0;
  color: #f8fafc;
  font-size: clamp(30px, 3.1vw, 46px);
  font-weight: 700;
  line-height: 1.18;
  letter-spacing: -0.025em;
  text-wrap: balance;
  text-shadow: 0 4px 28px rgba(2, 14, 18, 0.45);
  animation: login-title-in 0.8s cubic-bezier(0.22, 0.61, 0.36, 1) 0.22s both;
}

.hero-sub {
  margin: 16px 0 0;
  max-width: 48ch;
  color: rgba(226, 244, 242, 0.76);
  font-size: 15px;
  line-height: 1.75;
  animation: login-rise 0.65s ease 0.38s both;
}

.hero-actions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
  margin-top: 24px;
  pointer-events: auto;
  animation: login-rise 0.65s ease 0.48s both;
}

.enter-btn {
  display: inline-flex;
  align-items: center;
  gap: 9px;
  padding: 12px 22px 12px 24px;
  border: 0;
  border-radius: 999px;
  background: #f8fafc;
  color: #0f172a;
  font-family: inherit;
  font-size: 14.5px;
  font-weight: 650;
  cursor: pointer;
  box-shadow: 0 12px 28px rgba(2, 14, 18, 0.36);
  transition: transform 200ms var(--qh-ease), box-shadow 200ms var(--qh-ease), background-color 200ms ease;
}

.enter-btn:hover {
  background: #ffffff;
  transform: translateY(-1px);
  box-shadow: 0 16px 36px rgba(2, 14, 18, 0.44);
}

.enter-arw {
  width: 13px;
  height: 11px;
  transition: transform 200ms var(--qh-ease);
}

.enter-btn:hover .enter-arw {
  transform: translateX(3px);
}

.role-shortcut {
  display: inline-flex;
  align-items: center;
  padding: 10px 16px;
  border: 1px solid rgba(255, 255, 255, 0.22);
  border-radius: 999px;
  background: rgba(255, 255, 255, 0.06);
  color: #e2f4f2;
  font-size: 13px;
  font-weight: 550;
  text-decoration: none;
  transition: border-color 180ms ease, background-color 180ms ease, color 180ms ease;
}

.role-shortcut:hover {
  border-color: rgba(241, 213, 143, 0.65);
  background: rgba(216, 180, 90, 0.14);
  color: #f8e5b4;
}

.hero-pillars {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 10px;
  margin-top: 26px;
  animation: login-rise 0.65s ease 0.58s both;
}

.pillar-item {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: 10px 12px;
  border-radius: 12px;
  border: 1px solid rgba(255, 255, 255, 0.11);
  background: rgba(6, 23, 29, 0.52);
  backdrop-filter: blur(8px);
}

.pillar-item b {
  color: #f8fafc;
  font-size: 12.5px;
  font-weight: 650;
}

.pillar-item span {
  color: rgba(226, 244, 242, 0.64);
  font-size: 11.5px;
  line-height: 1.4;
}

.hero-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding-top: 14px;
  border-top: 1px solid rgba(255, 255, 255, 0.1);
  color: rgba(226, 244, 242, 0.48);
  font-family: var(--cf-font-mono);
  font-size: 11px;
  letter-spacing: 0.05em;
  animation: login-rise 0.7s ease 0.68s both;
}

/* ---------- 右侧控制台 ---------- */
.login-panel {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 16px;
  min-height: 100vh;
  min-height: 100svh;
  padding: 40px 36px;
  background:
    radial-gradient(520px 320px at 100% 0%, rgba(25, 81, 195, 0.07), transparent 64%),
    linear-gradient(180deg, #f5f7fb 0%, #edf1f7 100%);
  border-left: 1px solid rgba(203, 213, 225, 0.6);
}

.login-card {
  position: relative;
  width: min(452px, 100%);
  padding: 28px 30px 24px;
  border: 1px solid #e2e8f0;
  border-radius: 20px;
  background: #ffffff;
  box-shadow: 0 4px 12px rgba(15, 23, 42, 0.05), 0 24px 56px -16px rgba(15, 23, 42, 0.14);
  animation: login-card-in 0.7s cubic-bezier(0.22, 0.61, 0.36, 1) 0.25s both;
}

.login-card::before {
  content: '';
  position: absolute;
  top: 0;
  left: 26px;
  right: 26px;
  height: 2px;
  border-radius: 999px;
  background: linear-gradient(90deg, transparent, #1951c3 35%, #0d9488 65%, transparent);
}

.panel-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 18px;
}

.panel-eyebrow {
  margin: 0 0 4px;
  color: var(--qh-text-mute);
  font-family: var(--cf-font-mono);
  font-size: 10.5px;
  font-weight: 650;
  letter-spacing: 0.12em;
}

.panel-title {
  margin: 0;
  color: var(--qh-text);
  font-size: 24px;
  font-weight: 700;
  line-height: 1.25;
  letter-spacing: -0.02em;
}

.panel-sub {
  margin: 4px 0 0;
  color: var(--qh-text-sub);
  font-size: 13px;
}

.panel-badge {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 5px 10px;
  border-radius: 999px;
  background: var(--qh-teal-soft);
  color: #0f766e;
  font-family: var(--cf-font-mono);
  font-size: 11px;
  font-weight: 600;
  white-space: nowrap;
}

.panel-badge i {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--qh-teal);
}

/* 角色选择卡 */
.role-cards {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 8px;
  margin-bottom: 18px;
}

.role-card {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 2px;
  padding: 10px 10px 9px;
  border: 1px solid #e2e8f0;
  border-radius: 12px;
  background: #f8fafd;
  text-align: left;
  font-family: inherit;
  cursor: pointer;
  transition: border-color 180ms ease, background-color 180ms ease, box-shadow 180ms ease, transform 180ms ease;
}

.role-card:hover {
  border-color: #93c5fd;
  background: #ffffff;
}

.role-card.is-active {
  border-color: var(--qh-primary);
  background: #f0f5ff;
  box-shadow: 0 0 0 3px rgba(25, 81, 195, 0.12);
}

.role-card__tag {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 22px;
  height: 22px;
  margin-bottom: 4px;
  border-radius: 7px;
  background: #e2e8f0;
  color: #334155;
  font-size: 11px;
  font-weight: 700;
}

.role-card.is-active .role-card__tag {
  background: var(--qh-primary);
  color: #ffffff;
}

.role-card__name {
  font-size: 13.5px;
  font-weight: 650;
  color: var(--qh-text);
}

.role-card__desc {
  font-size: 11px;
  color: var(--qh-text-mute);
  line-height: 1.35;
}

.login-form {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.login-btn {
  width: 100%;
  height: 46px;
  margin-top: 6px;
  border: 0;
  border-radius: 11px !important;
  font-size: 15px;
  font-weight: 650;
  color: #fff;
  background-image: linear-gradient(135deg, #1d5ee0 0%, #1951c3 60%, #1443a6 100%);
  box-shadow: 0 8px 20px -6px rgba(25, 81, 195, 0.45), inset 0 1px 0 rgba(255, 255, 255, 0.22);
}

.login-btn:hover {
  box-shadow: 0 12px 26px -6px rgba(25, 81, 195, 0.55);
  transform: translateY(-1px);
}

/* 登录失败内联提示 */
.login-error {
  margin: 2px 0 10px;
  padding: 8px 12px;
  border: 1px solid rgba(220, 38, 38, 0.28);
  border-radius: 10px;
  background: #fef2f2;
  color: #b91c1c;
  font-size: 13px;
  line-height: 1.5;
}

.role-hint {
  margin: 12px 0 0;
  color: var(--qh-text-mute);
  font-size: 12px;
  line-height: 1.6;
}

.role-hint code {
  padding: 2px 6px;
  border-radius: 6px;
  background: #eef2f7;
  color: var(--qh-primary);
  font-family: var(--cf-font-mono);
  font-size: 11.5px;
}

.panel-foot {
  margin: 0;
  color: var(--qh-text-mute);
  font-family: var(--cf-font-mono);
  font-size: 11px;
  letter-spacing: 0.03em;
  text-align: center;
}

.login-live {
  position: absolute;
  width: 1px;
  height: 1px;
  margin: -1px;
  overflow: hidden;
  clip-path: inset(50%);
  white-space: nowrap;
}

@keyframes login-rise {
  from { opacity: 0; transform: translateY(12px); }
  to { opacity: 1; transform: translateY(0); }
}

@keyframes login-title-in {
  from { opacity: 0; transform: translateY(16px); clip-path: inset(0 0 100% 0); }
  to { opacity: 1; transform: translateY(0); clip-path: inset(0 0 0 0); }
}

@keyframes login-card-in {
  from { opacity: 0; transform: translateY(16px) scale(0.988); }
  to { opacity: 1; transform: translateY(0) scale(1); }
}

@media (max-width: 1200px) {
  .login-panel {
    padding: 32px 22px;
  }
}

@media (max-width: 1023px) {
  .login-shell {
    grid-template-columns: minmax(0, 1fr);
  }

  .login-hero {
    min-height: 460px;
  }

  .login-hero__inner {
    padding: 26px 22px;
  }

  .hero-pillars {
    grid-template-columns: 1fr;
  }

  .login-panel {
    min-height: auto;
    padding: 24px 16px 36px;
    border-left: 0;
    border-top: 1px solid var(--qh-border);
  }
}

@media (max-width: 520px) {
  .login-card {
    padding: 22px 18px 18px;
  }

  .role-cards {
    grid-template-columns: 1fr;
  }
}

@media (prefers-reduced-motion: reduce) {
  .brand-lockup,
  .hero-kicker,
  .hero-title,
  .hero-sub,
  .hero-actions,
  .hero-pillars,
  .hero-foot,
  .login-card {
    animation: none !important;
  }
}
</style>
