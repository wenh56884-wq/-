<template>
  <div class="page bento-page">
    <div class="bento-grid">
      <RouteHero
        class="bento-span-4 hero-slot qh-reveal qh-hero"
        :style="{ '--qh-index': 0 }"
        tone="teacher"
        eyebrow="校企协同 · 按岗找人"
        title="排名只来自授权池，分数只来自确定性引擎"
        desc="job_id 与 JD 文本必须且只能提供一个；候选人按授权范围展示脱敏信息，联系请求需候选人授权级别允许。"
        :stats="heroStats"
      >
        <template #actions>
          <el-button @click="router.push('/enterprise')">返回工作台</el-button>
        </template>
      </RouteHero>

      <!-- 检索控制台 -->
      <section class="bento-card bento-span-4 qh-reveal" :style="{ '--qh-index': 1 }">
        <el-form label-position="top" @submit.prevent>
          <div class="mode-bar">
            <div>
              <span class="bento-eyebrow" style="margin: 0">SEARCH MODE</span>
              <div class="mode-title">选择匹配方式</div>
            </div>
            <el-radio-group v-model="mode">
              <el-radio-button value="job">按已发布岗位</el-radio-button>
              <el-radio-button value="jd">按 JD 文本预览</el-radio-button>
            </el-radio-group>
          </div>

          <el-form-item v-if="mode === 'job'" label="选择岗位（仅进行中）" :error="jobSelectError">
            <el-select
              v-model="jobId"
              placeholder="选择要找人的岗位"
              style="width: min(380px, 100%)"
              :loading="jobsLoading"
              @change="jobSelectError = ''"
            >
              <el-option v-for="j in jobs" :key="j.job_id" :value="j.job_id" :label="j.title" />
            </el-select>
            <p v-if="jobsError" class="jobs-error" role="alert">
              {{ jobsError }}
              <button type="button" class="jobs-retry" :disabled="jobsLoading" @click="loadJobs">重试</button>
            </p>
          </el-form-item>

          <el-form-item v-else label="JD 文本（4–4000 字，仅预览排名，不能发起联系）" :error="jdInputError">
            <el-input
              v-model="jdText"
              type="textarea"
              :rows="4"
              maxlength="4000"
              show-word-limit
              placeholder="粘贴一段 JD，例如：熟悉 Java、Golang，参与服务端研发，要求本科。"
              @input="jdInputError = ''"
            />
          </el-form-item>

          <div class="filter-row">
            <el-form-item label="专业（精确过滤）">
              <el-input v-model="major" placeholder="如：数据科学与大数据技术" style="width: 230px" />
            </el-form-item>
            <el-form-item label="方向关键词">
              <el-input v-model="direction" placeholder="如：后端" style="width: 170px" />
            </el-form-item>
            <el-form-item label="技能附加筛选（逗号分隔）">
              <el-input v-model="skillsInput" placeholder="如：Java, Golang" style="width: 220px" />
            </el-form-item>
            <el-form-item label="返回人数上限">
              <el-input-number v-model="topN" :min="1" :max="100" />
            </el-form-item>
            <el-form-item label=" ">
              <el-button type="primary" :loading="searching" @click="onSearch">开始找人</el-button>
            </el-form-item>
          </div>
        </el-form>
      </section>

      <!-- 状态反馈 -->
      <StatePanel
        v-if="error"
        class="bento-span-4"
        :variant="errorStatus === 403 ? 'forbidden' : errorStatus === 409 ? 'conflict' : 'error'"
        :code="errorStatus ? `HTTP ${errorStatus}` : ''"
        :title="error"
        desc="本页不使用示例数字代替真实结果，请检查入参或权限后重试。"
        retryable
        :retrying="searching"
        @retry="onSearch"
      />

      <StatePanel
        v-else-if="searching"
        class="bento-span-4"
        variant="loading"
        title="正在按确定性引擎对授权池候选人评分并排名…"
      />

      <!-- 检索结果 -->
      <template v-else-if="result">
        <section class="bento-card bento-span-4 meta-line qh-reveal" :style="{ '--qh-index': 2 }">
          <el-tag type="info" size="small">引擎 {{ result.engine_version || '—' }}</el-tag>
          <el-tag type="info" size="small">评分 {{ result.score_engine || '—' }}</el-tag>
          <el-tag v-if="result.term" type="info" size="small">学期 {{ result.term }}</el-tag>
          <span class="meta-note">{{ result.note || '—' }}</span>
        </section>

        <section
          v-for="(item, idx) in result.items"
          :key="item.candidate_key"
          class="bento-card bento-span-4 candidate-card qh-reveal"
          :style="{ '--qh-index': Math.min(idx + 3, 10) }"
        >
          <div class="candidate-head">
            <div class="candidate-id-block">
              <span class="candidate-badge">候选</span>
              <div>
                <div class="candidate-name-row">
                  <span class="candidate-name">{{ item.display_name || '—' }}</span>
                  <el-tag v-if="item.cold_start" type="warning" size="small">冷启动</el-tag>
                  <el-tag size="small" :type="item.contact_allowed ? 'success' : 'info'" effect="light">
                    {{ item.contact_allowed ? '已授权联系' : '仅授权查看画像' }}
                  </el-tag>
                </div>
                <div class="candidate-meta">
                  {{ item.college || '—' }} · {{ item.major || '—' }} · {{ item.grade || '—' }}
                </div>
              </div>
            </div>

            <div class="candidate-score-box">
              <span class="score-label">综合匹配分</span>
              <strong class="score-num qh-tech-gradient-text">{{ displayScore(item.final_score) }}</strong>
            </div>
          </div>

          <!-- 维度分（后端原值，不做换算） -->
          <div class="dims-grid">
            <div v-for="(v, k) in item.dims" :key="k" class="dim-pill">
              <div class="dim-pill-top">
                <span class="dim-label">{{ dimLabel(k) }}</span>
                <span class="dim-value">{{ displayScore(v) }}</span>
              </div>
            </div>
            <div class="dim-pill is-academic">
              <div class="dim-pill-top">
                <span class="dim-label">学业成绩</span>
                <span class="dim-value">{{ displayScore(item.academic_score) }}</span>
              </div>
            </div>
          </div>

          <!-- 三段式证据矩阵 -->
          <div class="tri-grid">
            <div class="tri-col is-hit">
              <h4>命中项</h4>
              <ul v-if="item['命中']?.length" class="plain-list">
                <li v-for="(h, i) in item['命中']" :key="i">{{ h }}</li>
              </ul>
              <span v-else class="empty-inline">暂无命中项</span>
            </div>
            <div class="tri-col is-gap">
              <h4>缺口项</h4>
              <ul v-if="item['缺口']?.length" class="plain-list">
                <li v-for="(g, i) in item['缺口']" :key="i">{{ g }}</li>
              </ul>
              <span v-else class="empty-inline">暂无缺口项</span>
            </div>
            <div class="tri-col is-advice">
              <h4>评估建议</h4>
              <ul v-if="item['建议']?.length" class="plain-list">
                <li v-for="(s, i) in item['建议']" :key="i">{{ s }}</li>
              </ul>
              <span v-else class="empty-inline">暂无建议</span>
            </div>
          </div>

          <div v-if="mode === 'job'" class="candidate-actions">
            <el-button size="small" type="primary" @click="goDetail(item.candidate_key)">
              查看画像详情与发起联系 ↗
            </el-button>
          </div>
        </section>

        <StatePanel
          v-if="!result.items.length"
          class="bento-span-4"
          variant="empty"
          :title="result.note || '当前条件下没有匹配候选人'"
          desc="查无如实报：引擎不会用示例候选人或历史快照补位。"
        />
      </template>

      <StatePanel
        v-else
        class="bento-span-4"
        variant="empty"
        title="选择岗位或粘贴 JD 后开始找人"
        desc="候选池只包含学校明确授权的企业候选人，排名与维度分由确定性引擎实时生成。"
      />
    </div>
  </div>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus/es/components/message/index.mjs'

import { listJobs, searchCandidates } from '../api/enterprise'
import { errorMessage } from '../api/http'
import RouteHero from '../components/brand/RouteHero.vue'
import StatePanel from '../components/common/StatePanel.vue'

const route = useRoute()
const router = useRouter()

const DIM_LABELS = {
  major_match: '专业匹配',
  gpa_gate: '成绩门槛',
  skill_cover: '技能覆盖',
  interest_fit: '意向契合',
  soft_skills: '软技能',
  potential: '潜力'
}

const mode = ref('job')
const jobId = ref(null)
const jdText = ref('')
const major = ref('')
const direction = ref('')
const skillsInput = ref('')
const topN = ref(20)

const jobSelectError = ref('')
const jdInputError = ref('')
const jobs = ref([])
const jobsLoading = ref(false)
const jobsError = ref('')
const searching = ref(false)
const error = ref('')
const errorStatus = ref(0)
const result = ref(null)

const heroStats = computed(() => [
  { label: '匹配候选人', value: result.value === null ? '—' : displayScore(result.value.candidate_cnt), tone: 'good' },
  { label: '数据来源', value: '授权池', tone: 'unknown' }
])

function displayScore(value) {
  // 原样展示：不做四舍五入、不换算；仅把「无值」统一显示为 —（0 是有效值，照常显示）
  if (value === null || value === undefined) return '—'
  if (typeof value === 'number' && Number.isNaN(value)) return '—'
  if (typeof value === 'string' && value.trim() === '') return '—'
  return value
}

function dimLabel(key) {
  return DIM_LABELS[key] || key
}

async function loadJobs() {
  jobsLoading.value = true
  jobsError.value = ''
  try {
    const { data } = await listJobs({ status: 'open', page: 1, page_size: 100 })
    jobs.value = data.items || []
  } catch (err) {
    jobs.value = []
    jobsError.value = errorMessage(err, '岗位列表读取失败')
  } finally {
    jobsLoading.value = false
  }
}

function buildPayload() {
  const payload = { top_n: topN.value }
  if (mode.value === 'job') {
    payload.job_id = jobId.value
  } else {
    payload.jd_text = jdText.value
  }
  if (major.value.trim()) payload.major = major.value.trim()
  if (direction.value.trim()) payload.direction = direction.value.trim()
  const tags = skillsInput.value.split(/[,，]/).map((s) => s.trim()).filter(Boolean)
  if (tags.length) payload.skill_tags = tags
  return payload
}

async function onSearch() {
  if (searching.value) return
  jobSelectError.value = ''
  jdInputError.value = ''
  error.value = ''
  errorStatus.value = 0
  if (mode.value === 'job' && !jobId.value) {
    jobSelectError.value = '请先选择一个进行中的岗位'
    ElMessage.warning('请先选择岗位')
    return
  }
  if (mode.value === 'jd' && jdText.value.trim().length < 4) {
    jdInputError.value = 'JD 文本至少需要 4 个字符'
    ElMessage.warning('JD 文本至少 4 个字')
    return
  }
  if (!Number.isInteger(topN.value) || topN.value < 1 || topN.value > 100) {
    ElMessage.warning('返回人数上限需为 1–100 的整数')
    return
  }
  searching.value = true
  try {
    const { data } = await searchCandidates(buildPayload())
    result.value = data
  } catch (err) {
    result.value = null
    errorStatus.value = err?.response?.status || 0
    error.value = errorMessage(err, '候选人检索失败，请稍后重试')
  } finally {
    searching.value = false
  }
}

function goDetail(candidateKey) {
  router.push({
    path: '/enterprise/candidate',
    query: { key: candidateKey, job_id: String(jobId.value) }
  })
}

onMounted(() => {
  const fromQuery = Number(route.query.job_id)
  if (Number.isFinite(fromQuery) && fromQuery >= 1) {
    jobId.value = fromQuery
  }
  loadJobs()
})
</script>

<style scoped>
.mode-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  padding-bottom: 14px;
  margin-bottom: 14px;
  border-bottom: 1px solid var(--qh-border);
}

.mode-title {
  font-size: 16px;
  font-weight: 700;
  color: var(--qh-text);
}

.filter-row {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 20px;
  align-items: flex-end;
}

.jobs-error {
  margin: 6px 0 0;
  font-size: 12.5px;
  color: var(--qh-red);
}

.jobs-retry {
  margin-left: 8px;
  padding: 0;
  border: 0;
  background: none;
  color: var(--qh-primary);
  font: inherit;
  font-weight: 600;
  cursor: pointer;
  text-decoration: underline;
}

.meta-line {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  padding: 14px 20px;
}

.meta-note {
  color: var(--qh-text-sub);
  font-size: 13px;
}

.candidate-card {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.candidate-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 14px;
  flex-wrap: wrap;
}

.candidate-id-block {
  display: flex;
  align-items: center;
  gap: 12px;
  min-width: 0;
}

.candidate-badge {
  width: 36px;
  height: 36px;
  flex: 0 0 36px;
  border-radius: 10px;
  background: #eaf0ff;
  color: var(--qh-primary);
  font-size: 11px;
  font-weight: 700;
  display: inline-flex;
  align-items: center;
  justify-content: center;
}

.candidate-name-row {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.candidate-name {
  font-size: 17px;
  font-weight: 700;
  color: var(--qh-text);
}

.candidate-meta {
  margin-top: 2px;
  color: var(--qh-text-mute);
  font-size: 13px;
}

.candidate-score-box {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  padding: 8px 14px;
  border-radius: 12px;
  background: #f8fafd;
  border: 1px solid var(--qh-border);
}

.score-label {
  font-size: 11px;
  color: var(--qh-text-mute);
}

.score-num {
  font-family: var(--cf-font-mono);
  font-size: 24px;
  font-weight: 750;
  line-height: 1.1;
}

.dims-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(150px, 1fr));
  gap: 10px;
}

.dim-pill {
  padding: 9px 11px;
  border-radius: 10px;
  background: #f8fafd;
  border: 1px solid var(--qh-border);
}

.dim-pill.is-academic {
  background: #f0f5ff;
  border-color: #c5d6fb;
}

.dim-pill-top {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 6px;
}

.dim-label {
  font-size: 12px;
  color: var(--qh-text-sub);
}

.dim-value {
  font-family: var(--cf-font-mono);
  font-size: 14px;
  font-weight: 700;
  color: var(--qh-text);
}


.tri-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 12px;
}

.tri-col {
  padding: 12px 14px;
  border-radius: 12px;
  background: #f8fafd;
  border: 1px solid var(--qh-border);
}

.tri-col.is-hit {
  background: #f2fbf9;
  border-color: #cdebe6;
}

.tri-col.is-gap {
  background: #fffcf3;
  border-color: #fae3af;
}

.tri-col h4 {
  margin: 0 0 8px;
  font-size: 12.5px;
  font-weight: 700;
  color: var(--qh-text);
}

.tri-col.is-hit h4 { color: #0f766e; }
.tri-col.is-gap h4 { color: #b45309; }
.tri-col.is-advice h4 { color: var(--qh-primary); }

.plain-list {
  margin: 0;
  padding-left: 16px;
  font-size: 13px;
  line-height: 1.65;
  color: var(--qh-text-sub);
}

.empty-inline {
  font-size: 12.5px;
  color: var(--qh-text-mute);
}

.candidate-actions {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 10px;
}

@media (max-width: 900px) {
  .tri-grid {
    grid-template-columns: 1fr;
  }
}
</style>
