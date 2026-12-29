<template>
  <section class="route-hero" :class="`route-hero--${tone}`">
    <div class="route-hero__grid" aria-hidden="true" />
    <div class="route-hero__content">
      <div class="route-hero__copy">
        <p v-if="eyebrow" class="route-hero__eyebrow">
          <span class="eyebrow-dot" aria-hidden="true" />
          {{ eyebrow }}
        </p>
        <h2 class="route-hero__title">{{ title }}</h2>
        <p v-if="desc" class="route-hero__desc">{{ desc }}</p>
        <div v-if="$slots.actions" class="route-hero__actions">
          <slot name="actions" />
        </div>
      </div>

      <div v-if="stats.length" class="route-hero__stats">
        <div
          v-for="stat in stats"
          :key="stat.label"
          class="route-stat"
          :class="stat.tone ? `route-stat--${stat.tone}` : ''"
        >
          <span class="route-stat__label">{{ stat.label }}</span>
          <b class="route-stat__value">
            {{ stat.value }}<small v-if="stat.suffix">{{ stat.suffix }}</small>
          </b>
        </div>
      </div>
    </div>
  </section>
</template>

<script setup>
defineProps({
  tone: { type: String, default: 'teacher' },
  eyebrow: { type: String, default: '' },
  title: { type: String, default: '' },
  desc: { type: String, default: '' },
  stats: { type: Array, default: () => [] }
})
</script>

<style scoped>
.route-hero {
  position: relative;
  overflow: hidden;
  padding: 22px 26px;
  border: 1px solid var(--qh-border, #e2e8f0);
  border-radius: 16px;
  background:
    linear-gradient(115deg, rgba(25, 81, 195, 0.035) 0%, rgba(13, 148, 136, 0.025) 45%, #ffffff 85%),
    #ffffff;
  box-shadow: var(--qh-shadow);
}

/* 左侧角色航标线 */
.route-hero::before {
  content: '';
  position: absolute;
  left: 0;
  top: 18px;
  bottom: 18px;
  width: 4px;
  border-radius: 0 4px 4px 0;
  background: linear-gradient(180deg, #1951c3 0%, #0d9488 100%);
}

.route-hero--student::before {
  background: linear-gradient(180deg, #0d9488 0%, #1951c3 100%);
}

/* 极淡工程坐标底纹（仅右侧装饰） */
.route-hero__grid {
  position: absolute;
  top: 0;
  right: 0;
  bottom: 0;
  width: 38%;
  pointer-events: none;
  background-image: radial-gradient(rgba(25, 81, 195, 0.12) 1px, transparent 1px);
  background-size: 16px 16px;
  mask-image: linear-gradient(240deg, rgba(0, 0, 0, 0.7), transparent 72%);
  -webkit-mask-image: linear-gradient(240deg, rgba(0, 0, 0, 0.7), transparent 72%);
}

.route-hero__content {
  position: relative;
  z-index: 1;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 24px 32px;
  flex-wrap: wrap;
  width: 100%;
}

.route-hero__copy {
  flex: 1 1 420px;
  min-width: 0;
}

.route-hero__eyebrow {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  margin: 0 0 8px;
  padding: 3px 10px 3px 8px;
  border-radius: 999px;
  background: #f1f5f9;
  color: var(--qh-text-sub, #475569);
  font-family: var(--cf-font-mono);
  font-size: 11.5px;
  font-weight: 600;
  letter-spacing: 0.03em;
}

.eyebrow-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--qh-primary, #1951c3);
}

.route-hero--student .eyebrow-dot {
  background: var(--qh-teal, #0d9488);
}

.route-hero__title {
  margin: 0;
  max-width: 60ch;
  color: var(--qh-text, #0f172a);
  font-size: clamp(19px, 1.8vw, 23px);
  font-weight: 700;
  line-height: 1.42;
  letter-spacing: -0.02em;
  text-wrap: balance;
  word-break: keep-all;
  overflow-wrap: anywhere;
}

.route-hero__desc {
  margin: 6px 0 0;
  max-width: 68ch;
  color: var(--qh-text-sub, #475569);
  font-size: 13.5px;
  line-height: 1.65;
}

.route-hero__actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 16px;
}

.route-hero__stats {
  display: flex;
  gap: 10px;
  flex-wrap: wrap;
}

.route-stat {
  min-width: 112px;
  padding: 12px 16px;
  border: 1px solid #e2e8f0;
  border-radius: 12px;
  background: rgba(248, 250, 253, 0.92);
  transition: border-color 180ms ease, background-color 180ms ease;
}

.route-stat:hover {
  border-color: #cbd5e1;
  background: #ffffff;
}

.route-stat__label {
  display: block;
  color: var(--qh-text-mute, #64748b);
  font-size: 12px;
  font-weight: 550;
  line-height: 1.4;
}

.route-stat__value {
  display: block;
  margin-top: 4px;
  color: var(--qh-text, #0f172a);
  font-size: 24px;
  font-weight: 700;
  line-height: 1.2;
  letter-spacing: -0.02em;
  font-variant-numeric: tabular-nums;
}

.route-stat__value small {
  margin-left: 3px;
  font-size: 12px;
  font-weight: 500;
  color: var(--qh-text-mute, #64748b);
}

.route-stat--red { border-color: #fecaca; background: #fef2f2; }
.route-stat--red .route-stat__value { color: #b91c1c; }

.route-stat--orange { border-color: #fde68a; background: #fffbeb; }
.route-stat--orange .route-stat__value { color: #b45309; }

.route-stat--yellow { border-color: #fef08a; background: #fefce8; }
.route-stat--yellow .route-stat__value { color: #a16207; }

.route-stat--good { border-color: #99f6e4; background: #f0fdfa; }
.route-stat--good .route-stat__value { color: #0f766e; }

.route-stat--unknown .route-stat__value { color: var(--qh-text-sub, #475569); }

@media (max-width: 1023px) {
  .route-hero {
    padding: 18px 18px 18px 22px;
  }

  .route-stat {
    flex: 1 1 96px;
  }
}

@media (max-width: 560px) {
  .route-hero {
    padding: 16px 16px 16px 20px;
  }

  .route-hero__content {
    gap: 14px;
  }

  .route-hero__actions {
    display: grid;
    grid-template-columns: minmax(0, 1fr);
    gap: 8px;
  }

  .route-hero__actions :slotted(*) {
    width: 100%;
    margin-left: 0;
  }

  .route-hero__stats {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 8px;
    width: 100%;
  }

  .route-stat {
    min-width: 0;
    padding: 9px 10px;
  }

  .route-stat__label {
    overflow: hidden;
    font-size: 11.5px;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .route-stat__value {
    font-size: 19px;
  }
}
</style>
