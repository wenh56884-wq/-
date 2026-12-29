<template>
  <div class="page nf">
    <div class="nf-card">
      <div class="nf-visual" aria-hidden="true">
        <svg viewBox="0 0 120 80" class="nf-compass">
          <path d="M12 64 C 36 52, 52 28, 74 34 S 98 18, 110 14" stroke="#cbd5e1" stroke-width="2" stroke-dasharray="4 5" fill="none" />
          <circle cx="74" cy="34" r="18" fill="#eaf0ff" stroke="#1951c3" stroke-width="1.5" />
          <path d="M74 22 L78 34 L74 46 L70 34 Z" fill="#1951c3" />
          <circle cx="74" cy="34" r="2.5" fill="#fff" />
        </svg>
        <div class="nf-code">404</div>
      </div>

      <span class="nf-eyebrow">OFF COURSE · 航线偏航</span>
      <h2 class="nf-title">当前页面不存在或无权访问</h2>
      <p class="nf-desc">
        访问路径可能输入有误，或该板块未对当前登录角色（{{ roleText }}）开放。
      </p>

      <div class="nf-actions">
        <el-button type="primary" @click="goHome">回到{{ roleHomeLabel }}</el-button>
        <el-button v-if="canBack" @click="goBack">返回上一页</el-button>
      </div>

      <div class="nf-path">
        <span>访问地址</span>
        <code>{{ route.fullPath }}</code>
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { currentRole } from '../api/http'

const route = useRoute()
const router = useRouter()
const role = currentRole()

const canBack = computed(() => window.history.length > 1)
const roleText = computed(() =>
  role === 'teacher' ? '教师端' : role === 'enterprise' ? '企业端' : role === 'student' ? '学生端' : '未登录'
)
const roleHomeLabel = computed(() =>
  role === 'teacher' ? '教师驾驶舱' : role === 'enterprise' ? '企业工作台' : role === 'student' ? '我的画像' : '登录页'
)

function goHome() {
  if (!role) {
    router.push('/login')
    return
  }
  router.push(role === 'teacher' ? '/teacher' : role === 'enterprise' ? '/enterprise' : '/student')
}

function goBack() {
  router.back()
}
</script>

<style scoped>
.nf {
  display: flex;
  align-items: center;
  justify-content: center;
  min-height: 62vh;
}

.nf-card {
  width: min(480px, 100%);
  padding: 34px 30px;
  text-align: center;
  background: var(--qh-surface, #ffffff);
  border: 1px solid var(--qh-border, #e2e8f0);
  border-radius: 20px;
  box-shadow: var(--qh-shadow);
}

.nf-visual {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 14px;
  margin-bottom: 12px;
}

.nf-compass {
  width: 96px;
  height: 64px;
}

.nf-code {
  font-family: var(--cf-font-mono);
  font-size: 48px;
  font-weight: 800;
  line-height: 1;
  letter-spacing: -0.02em;
  background: linear-gradient(135deg, #1951c3 0%, #0d9488 100%);
  -webkit-background-clip: text;
  background-clip: text;
  color: transparent;
  font-variant-numeric: tabular-nums;
}

.nf-eyebrow {
  display: inline-block;
  margin-bottom: 6px;
  padding: 3px 10px;
  border-radius: 999px;
  background: #f1f5f9;
  color: var(--qh-text-mute, #64748b);
  font-family: var(--cf-font-mono);
  font-size: 11px;
  font-weight: 650;
  letter-spacing: 0.08em;
}

.nf-title {
  margin: 4px 0 8px;
  font-size: 20px;
  font-weight: 700;
  color: var(--qh-text, #0f172a);
}

.nf-desc {
  margin: 0 auto;
  font-size: 14px;
  line-height: 1.65;
  color: var(--qh-text-sub, #475569);
}

.nf-actions {
  display: flex;
  justify-content: center;
  flex-wrap: wrap;
  gap: 10px;
  margin-top: 22px;
}

.nf-path {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  justify-content: center;
  margin-top: 20px;
  padding: 8px 12px;
  border-radius: 10px;
  background: #f8fafd;
  border: 1px solid #e2e8f0;
  font-size: 12px;
  color: var(--qh-text-mute, #64748b);
  word-break: break-all;
}

.nf-path code {
  padding: 2px 6px;
  border-radius: 6px;
  background: #eaf0ff;
  color: var(--qh-primary, #1951c3);
  font-family: var(--cf-font-mono);
  font-size: 11.5px;
}
</style>
