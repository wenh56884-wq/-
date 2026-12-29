<template>
  <section
    class="bento-card state-panel"
    :class="[`is-${variant}`, { 'is-compact': compact }]"
    :role="variant === 'error' ? 'alert' : 'status'"
  >
    <div v-if="variant === 'loading'" class="state-loading">
      <div class="state-spinner" aria-hidden="true">
        <span />
        <span />
      </div>
      <div class="state-copy">
        <h3 class="state-title">{{ title || '正在同步引擎数据…' }}</h3>
        <p v-if="desc" class="state-desc">{{ desc }}</p>
      </div>
    </div>

    <div v-else class="state-body">
      <div class="state-icon" aria-hidden="true">
        <svg v-if="variant === 'error'" viewBox="0 0 24 24">
          <circle cx="12" cy="12" r="9" />
          <path d="M12 8v5M12 16h.01" />
        </svg>
        <svg v-else-if="variant === 'forbidden'" viewBox="0 0 24 24">
          <rect x="4" y="10" width="16" height="10" rx="2" />
          <path d="M8 10V7a4 4 0 1 1 8 0v3" />
        </svg>
        <svg v-else-if="variant === 'conflict'" viewBox="0 0 24 24">
          <path d="M10.3 3.9L1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z" />
          <path d="M12 9v4M12 17h.01" />
        </svg>
        <svg v-else viewBox="0 0 24 24">
          <circle cx="11" cy="11" r="7" />
          <path d="M20 20l-3.5-3.5M8.5 11h5" />
        </svg>
      </div>

      <div class="state-copy">
        <span v-if="codeBadge" class="state-code">{{ codeBadge }}</span>
        <h3 class="state-title">{{ title }}</h3>
        <p v-if="desc" class="state-desc">{{ desc }}</p>
      </div>

      <div v-if="$slots.actions || retryable" class="state-actions">
        <slot name="actions">
          <el-button v-if="retryable" type="primary" :loading="retrying" @click="$emit('retry')">
            {{ retryText }}
          </el-button>
        </slot>
      </div>
    </div>
  </section>
</template>

<script setup>
import { computed } from 'vue'

const props = defineProps({
  // loading | empty | error | forbidden | conflict
  variant: { type: String, default: 'empty' },
  title: { type: String, default: '' },
  desc: { type: String, default: '' },
  code: { type: [String, Number], default: '' },
  retryable: { type: Boolean, default: false },
  retrying: { type: Boolean, default: false },
  retryText: { type: String, default: '重新加载' },
  compact: { type: Boolean, default: false }
})

defineEmits(['retry'])

const codeBadge = computed(() => {
  if (props.code) return String(props.code)
  if (props.variant === 'forbidden') return 'HTTP 403 · 权限边界'
  if (props.variant === 'conflict') return 'HTTP 409 · 状态冲突'
  return ''
})
</script>

<style scoped>
.state-panel {
  min-height: 200px;
  display: flex;
  align-items: center;
  padding: 28px;
}

.state-panel.is-compact {
  min-height: 132px;
  padding: 20px 22px;
}

.state-panel.is-error {
  border-color: rgba(220, 38, 38, 0.28);
  background: linear-gradient(135deg, #fffafa 0%, #ffffff 42%);
}

.state-panel.is-forbidden {
  border-color: rgba(217, 119, 6, 0.32);
  background: linear-gradient(135deg, #fffcf5 0%, #ffffff 42%);
}

.state-panel.is-conflict {
  border-color: rgba(217, 119, 6, 0.36);
  background: linear-gradient(135deg, #fffbeb 0%, #ffffff 42%);
}

.state-loading,
.state-body {
  display: flex;
  align-items: center;
  gap: 18px;
  flex-wrap: wrap;
  width: 100%;
}

.state-spinner {
  position: relative;
  width: 40px;
  height: 40px;
  flex: 0 0 40px;
}

.state-spinner span {
  position: absolute;
  inset: 0;
  border-radius: 50%;
  border: 2.5px solid rgba(25, 81, 195, 0.14);
  border-top-color: var(--qh-primary, #1951c3);
  animation: sp-spin 0.9s linear infinite;
}

.state-spinner span:last-child {
  inset: 7px;
  border-top-color: var(--qh-teal, #0d9488);
  animation-direction: reverse;
  animation-duration: 1.3s;
}

@keyframes sp-spin {
  to { transform: rotate(360deg); }
}

.state-icon {
  width: 44px;
  height: 44px;
  flex: 0 0 44px;
  border-radius: 12px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  background: #f1f5f9;
  color: var(--qh-text-sub, #475569);
}

.is-error .state-icon {
  background: #fef2f2;
  color: var(--qh-red, #dc2626);
}

.is-forbidden .state-icon,
.is-conflict .state-icon {
  background: #fef6e6;
  color: var(--qh-orange, #d97706);
}

.state-icon svg {
  width: 22px;
  height: 22px;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.8;
  stroke-linecap: round;
  stroke-linejoin: round;
}

.state-copy {
  flex: 1 1 260px;
  min-width: 0;
}

.state-code {
  display: inline-block;
  margin-bottom: 4px;
  padding: 2px 8px;
  border-radius: 999px;
  background: #f1f5f9;
  color: var(--qh-text-sub, #475569);
  font-family: var(--cf-font-mono);
  font-size: 11px;
  font-weight: 600;
}

.is-error .state-code {
  background: #fee2e2;
  color: #b91c1c;
}

.is-forbidden .state-code,
.is-conflict .state-code {
  background: #fef3c7;
  color: #b45309;
}

.state-title {
  margin: 0;
  font-size: 16px;
  font-weight: 650;
  color: var(--qh-text, #0f172a);
}

.is-error .state-title {
  color: #b91c1c;
}

.state-desc {
  margin: 4px 0 0;
  font-size: 13.5px;
  line-height: 1.6;
  color: var(--qh-text-sub, #475569);
}

.state-actions {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}

@media (prefers-reduced-motion: reduce) {
  .state-spinner span {
    animation: none;
  }
}
</style>
