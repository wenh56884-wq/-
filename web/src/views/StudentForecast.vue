<template>
  <div class="page bento-page">
    <div class="bento-grid">
      <el-alert
        class="trust-bar bento-span-4"
        type="success"
        :closable="false"
        show-icon
        title="预测数值来自确定性引擎（按学期序列加权回归外推），非大模型生成"
      />

      <div class="live-bar bento-span-4">
        <div class="live-bar-left">
          <span class="live-dot" :class="{ 'is-ready': data.available }" aria-hidden="true" />
          <span v-if="data.available">
            预测目标学期 <b>{{ data.next_term }}</b>（基线学期 {{ data.base_term }}）
          </span>
          <span v-else>暂不可生成下学期预测</span>
        </div>
        <el-button size="small" :loading="loading" @click="load">刷新预测</el-button>
      </div>

      <StatePanel
        v-if="loading"
        class="bento-span-4"
        variant="loading"
        title="正在基于历史学期成绩序列外推下学期表现…"
      />

      <StatePanel
        v-else-if="tip && !data.available"
        class="bento-span-4"
        variant="empty"
        :title="tip"
        desc="需要至少 2 个有效历史学期的成绩序列才可进行确定性回归预测。"
        retryable
        @retry="load"
      />

      <template v-else>
        <el-card shadow="never" class="bento-span-2 fc-card">
          <template #header>
            <div class="fc-card-head">
              <span class="card-title" style="margin: 0">下学期均分预测</span>
              <span class="bento-eyebrow" style="margin: 0">GPA FORECAST</span>
            </div>
          </template>
          <template v-if="gpa.predicted !== null && gpa.predicted !== undefined">
            <div class="fc-hero-row">
              <div class="fc-hero qh-tech-gradient-text">{{ gpa.predicted }}</div>
              <div class="fc-range-pill">
                <span>95% 置信区间</span>
                <b>{{ gpa.low }} ~ {{ gpa.high }}</b>
              </div>
            </div>
            <div class="fc-tags">
              <el-tag size="small" :type="trendType(gpa.trend)">趋势 {{ gpa.trend }}</el-tag>
              <el-tag size="small" effect="plain">斜率 {{ gpa.slope }} 分/学期</el-tag>
              <el-tag size="small" effect="plain">置信 {{ gpa.confidence }}（{{ gpa.terms_used }} 学期）</el-tag>
            </div>
          </template>
          <el-empty v-else description="历史学期不足，无法预测" :image-size="60" />
        </el-card>

        <el-card shadow="never" class="bento-span-2 fc-card">
          <template #header>
            <div class="fc-card-head">
              <span class="card-title" style="margin: 0">挂科风险 / 预警走向</span>
              <span class="bento-eyebrow" style="margin: 0">RISK OUTLOOK</span>
            </div>
          </template>
          <template v-if="data.available">
            <div class="fc-hero-row">
              <div class="fc-hero">
                {{ fail.predicted === null || fail.predicted === undefined ? '—' : fail.predicted }}
                <span class="fc-unit">门</span>
              </div>
              <div class="fc-tags" style="margin-top: 0">
                <el-tag size="small" :type="levelType(level.level)" effect="dark">
                  预警走向 {{ levelText(level.level) }}
                </el-tag>
                <el-tag size="small" effect="plain">风险分 {{ level.risk_score ?? '—' }}</el-tag>
              </div>
            </div>
            <div class="fc-sub">下学期预计挂科门数（趋势 {{ fail.trend }}）</div>
            <ul v-if="level.reasons?.length" class="fc-reasons">
              <li v-for="(r, i) in level.reasons" :key="i">{{ r }}</li>
            </ul>
          </template>
          <el-empty v-else description="暂无预测" :image-size="60" />
        </el-card>

        <!-- 轨迹图 + 历史表格 -->
        <el-card shadow="never" class="bento-span-4 fc-card">
          <template #header>
            <div class="fc-card-head">
              <span class="card-title" style="margin: 0">学期均分轨迹与外推</span>
              <span class="bento-eyebrow" style="margin: 0">实线为历史学期 · 虚线为预测目标学期</span>
            </div>
          </template>
          <div v-if="history.length" class="fc-split">
            <div ref="chartRef" class="fc-chart" />
            <el-table :data="history" size="small" border stripe max-height="250" class="fc-hist-table">
              <el-table-column prop="term" label="学期" min-width="115" />
              <el-table-column prop="gpa" label="均分" width="80" />
              <el-table-column prop="fail_count" label="挂科" width="70" />
              <el-table-column prop="course_count" label="课程" width="70" />
            </el-table>
          </div>
          <el-empty v-else description="无历史成绩" :image-size="60" />
        </el-card>

        <el-card shadow="never" class="bento-span-4 fc-card">
          <template #header>
            <div class="fc-card-head">
              <span class="card-title" style="margin: 0">需重点补强的课程</span>
              <span class="bento-eyebrow" style="margin: 0">COURSE WATCHLIST</span>
            </div>
          </template>
          <el-table v-if="risky.length" :data="risky" size="small" border stripe max-height="260">
            <el-table-column prop="course_name" label="课程" min-width="160" />
            <el-table-column prop="last_score" label="最近得分" width="110" />
            <el-table-column label="该课挂科率" width="120">
              <template #default="{ row }">{{ pct(row.course_fail_rate) }}</template>
            </el-table-column>
            <el-table-column label="风险" width="96">
              <template #default="{ row }">
                <el-tag size="small" :type="riskType(row.risk_level)" effect="dark">{{ row.risk_level }}</el-tag>
              </template>
            </el-table-column>
          </el-table>
          <el-empty v-else description="暂无薄弱课程" :image-size="60" />

          <div v-if="data.assumptions?.length" class="fc-note">
            <div class="fc-note-title">口径说明</div>
            <ul>
              <li v-for="(a, i) in data.assumptions" :key="i">{{ a }}</li>
            </ul>
          </div>
        </el-card>
      </template>
    </div>
  </div>
</template>

<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import echarts from '../utils/echarts'
import http from '../api/http'
import StatePanel from '../components/common/StatePanel.vue'

const loading = ref(false)
const tip = ref('')
const data = ref({})
const chartRef = ref(null)
let chart = null

const gpa = computed(() => data.value.gpa_forecast || {})
const fail = computed(() => data.value.fail_forecast || {})
const level = computed(() => data.value.level_forecast || {})
const history = computed(() => data.value.history || [])
const risky = computed(() => data.value.risky_courses || [])

function trendType(t) {
  if (t === '上升') return 'success'
  if (t === '下降') return 'danger'
  return 'info'
}

function levelType(l) {
  if (l === 'red') return 'danger'
  if (l === 'orange' || l === 'yellow') return 'warning'
  if (l === 'none') return 'success'
  return 'info'
}

function levelText(l) {
  const map = {
    red: '红色预警', orange: '橙色预警', yellow: '黄色预警',
    none: '正常', unknown: '数据不足'
  }
  return map[l] || '—'
}

function riskType(r) {
  if (r === '高') return 'danger'
  if (r === '中') return 'warning'
  return 'info'
}

function pct(v) {
  return v === null || v === undefined ? '—' : (Number(v) * 100).toFixed(1) + '%'
}

function renderTrajectory() {
  if (!chartRef.value || !history.value.length) return
  chart = chart || echarts.init(chartRef.value)
  const terms = history.value.map((r) => r.term)
  const histVals = history.value.map((r) => r.gpa)
  const hasPred = gpa.value?.predicted !== null && gpa.value?.predicted !== undefined && data.value?.next_term
  const allTerms = hasPred ? [...terms, `${data.value.next_term} (预测)`] : terms
  const actualSeries = hasPred ? [...histVals, null] : histVals
  const predSeries = hasPred
    ? [...histVals.slice(0, -1).map(() => null), histVals[histVals.length - 1], gpa.value.predicted]
    : []

  chart.setOption({
    grid: { left: 42, right: 20, top: 28, bottom: 32 },
    tooltip: { trigger: 'axis' },
    legend: { right: 8, top: 0, textStyle: { color: '#475569', fontSize: 12 } },
    xAxis: {
      type: 'category',
      data: allTerms,
      axisLabel: { color: '#475569', fontSize: 11 },
      axisLine: { lineStyle: { color: '#cbd5e1' } }
    },
    yAxis: {
      type: 'value',
      scale: true,
      splitLine: { lineStyle: { color: '#eef2f7' } },
      axisLabel: { color: '#64748b', fontSize: 11 }
    },
    series: [
      {
        name: '历史均分',
        type: 'line',
        smooth: true,
        symbolSize: 8,
        data: actualSeries,
        lineStyle: { color: '#1951c3', width: 2.5 },
        itemStyle: { color: '#1951c3' },
        areaStyle: {
          color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [
            { offset: 0, color: 'rgba(25, 81, 195, 0.22)' },
            { offset: 1, color: 'rgba(25, 81, 195, 0.02)' }
          ])
        }
      },
      ...(hasPred
        ? [{
            name: '外推预测',
            type: 'line',
            symbolSize: 9,
            data: predSeries,
            lineStyle: { color: '#0d9488', width: 2.5, type: 'dashed' },
            itemStyle: { color: '#0d9488' }
          }]
        : [])
    ]
  }, true)
  chart.resize()
}

function onResize() {
  chart?.resize()
}

async function load() {
  loading.value = true
  tip.value = ''
  try {
    const { data: res } = await http.get('/forecast/me')
    data.value = res || {}
    if (res && !res.available) {
      tip.value = res.reason || '历史数据不足，暂不可预测'
    }
    await nextTick()
    renderTrajectory()
  } catch (err) {
    data.value = {}
    tip.value = err?.response?.data?.detail || '预测数据加载失败'
  } finally {
    loading.value = false
  }
}

onMounted(() => {
  window.addEventListener('resize', onResize)
  load()
})

onBeforeUnmount(() => {
  window.removeEventListener('resize', onResize)
  chart?.dispose()
  chart = null
})
</script>

<style scoped>
.live-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  padding: 10px 16px;
  background: #ffffff;
  border: 1px solid var(--qh-border);
  border-radius: 14px;
  font-size: 13.5px;
  color: var(--qh-text-sub);
}

.live-bar-left {
  display: flex;
  align-items: center;
  gap: 8px;
}

.live-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: #94a3b8;
}

.live-dot.is-ready {
  background: var(--qh-teal);
  box-shadow: 0 0 8px rgba(13, 148, 136, 0.5);
}

.fc-card-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
}

.fc-hero-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}

.fc-hero {
  font-family: var(--cf-font-mono);
  font-size: 40px;
  font-weight: 750;
  line-height: 1.05;
  font-variant-numeric: tabular-nums;
  color: var(--qh-text);
}

.fc-unit {
  font-size: 15px;
  font-weight: 500;
  margin-left: 4px;
  color: var(--qh-text-mute);
}

.fc-range-pill {
  display: flex;
  flex-direction: column;
  padding: 7px 12px;
  border-radius: 10px;
  background: #f8fafd;
  border: 1px solid var(--qh-border);
}

.fc-range-pill span {
  font-size: 11px;
  color: var(--qh-text-mute);
}

.fc-range-pill b {
  font-family: var(--cf-font-mono);
  font-size: 14px;
  color: var(--qh-text);
}

.fc-sub {
  margin-top: 8px;
  color: var(--qh-text-sub);
  font-size: 13.5px;
}

.fc-tags {
  margin-top: 12px;
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.fc-reasons {
  margin: 12px 0 0;
  padding-left: 18px;
  color: var(--qh-text-sub);
  font-size: 13.5px;
}

.fc-split {
  display: grid;
  grid-template-columns: minmax(0, 1.35fr) minmax(0, 1fr);
  gap: 18px;
  align-items: start;
}

.fc-chart {
  width: 100%;
  height: 250px;
}

.fc-note {
  margin-top: 14px;
  padding-top: 12px;
  border-top: 1px dashed var(--qh-border);
  color: var(--qh-text-mute);
  font-size: 13px;
}

.fc-note-title {
  font-weight: 650;
  color: var(--qh-text-sub);
  margin-bottom: 4px;
}

.fc-note ul {
  margin: 0;
  padding-left: 18px;
}

@media (max-width: 900px) {
  .fc-split {
    grid-template-columns: 1fr;
  }
}
</style>
