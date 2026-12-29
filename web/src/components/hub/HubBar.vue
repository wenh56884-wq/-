<template>
  <div class="hubbar" :class="{ 'is-flat': flat }">
    <div class="hubbar-inner">
      <div class="seg" role="tablist" :aria-label="ariaLabel">
        <button
          v-for="t in tabs"
          :key="t.key"
          class="seg-btn"
          :class="{ on: modelValue === t.key }"
          type="button"
          role="tab"
          :aria-selected="modelValue === t.key"
          @click="pick(t.key)"
        >
          <span class="seg-dot" aria-hidden="true" />
          <span class="seg-label">{{ t.label }}</span>
        </button>
      </div>
      <p v-if="activeHint" class="seg-hint">{{ activeHint }}</p>
    </div>
  </div>
</template>

<script setup>
import { computed } from 'vue'

const props = defineProps({
  tabs: { type: Array, required: true },
  modelValue: { type: String, required: true },
  ariaLabel: { type: String, default: '板块切换' },
  flat: { type: Boolean, default: false }
})
const emit = defineEmits(['update:modelValue', 'change'])

const activeHint = computed(
  () => props.tabs.find((t) => t.key === props.modelValue)?.hint || ''
)

function pick(key) {
  if (key === props.modelValue) return
  emit('update:modelValue', key)
  emit('change', key)
}
</script>

<style scoped>
.hubbar {
  position: sticky;
  top: var(--qh-topbar-h, 64px);
  z-index: 22;
  padding: 10px 0;
  background: rgba(243, 245, 249, 0.88);
  backdrop-filter: saturate(180%) blur(16px);
  -webkit-backdrop-filter: saturate(180%) blur(16px);
  border-bottom: 1px solid var(--qh-border, #e2e8f0);
}

.hubbar.is-flat {
  position: static;
  background: transparent;
  backdrop-filter: none;
  -webkit-backdrop-filter: none;
  border-bottom: 0;
  padding: 0;
}

.hubbar-inner {
  display: flex;
  align-items: center;
  gap: 14px;
  min-height: 40px;
  padding: 0 24px;
}

.seg {
  display: inline-flex;
  gap: 4px;
  padding: 4px;
  background: #ffffff;
  border: 1px solid var(--qh-border, #e2e8f0);
  border-radius: 12px;
  box-shadow: var(--qh-shadow-xs, 0 1px 2px rgba(15, 23, 42, 0.04));
  overflow-x: auto;
  scrollbar-width: none;
}

.seg::-webkit-scrollbar {
  display: none;
}

.seg-btn {
  position: relative;
  display: inline-flex;
  align-items: center;
  gap: 7px;
  flex: 0 0 auto;
  padding: 7px 15px;
  border: 0;
  border-radius: 8px;
  background: transparent;
  color: var(--qh-text-sub, #475569);
  font-family: inherit;
  font-size: 13.5px;
  font-weight: 550;
  white-space: nowrap;
  cursor: pointer;
  transition: background-color 160ms ease, color 160ms ease, box-shadow 160ms ease;
}

.seg-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: currentColor;
  opacity: 0.3;
  transition: opacity 160ms ease, transform 160ms ease;
}

.seg-btn:hover:not(.on) {
  color: var(--qh-text, #0f172a);
  background: #f1f5f9;
}

.seg-btn.on {
  color: #ffffff;
  background: linear-gradient(135deg, #1d5ee0 0%, #1951c3 100%);
  box-shadow: 0 4px 12px rgba(25, 81, 195, 0.28);
}

.seg-btn.on .seg-dot {
  opacity: 1;
  background: #93c5fd;
  transform: scale(1.1);
}

.seg-hint {
  margin: 0;
  min-width: 0;
  font-size: 12.5px;
  color: var(--qh-text-mute, #64748b);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

@media (max-width: 1023px) {
  .hubbar {
    top: 56px;
    padding: 8px 0;
  }

  .hubbar-inner {
    padding: 0 16px;
    gap: 10px;
  }

  .seg-btn {
    padding: 7px 13px;
    min-height: 36px;
  }

  .seg-hint {
    display: none;
  }
}

@media (prefers-reduced-motion: reduce) {
  .seg-btn,
  .seg-dot {
    transition: none;
  }
}
</style>
