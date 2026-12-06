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

      <!-- 筛选区 -->
      <section class="bento-card bento-span-4 qh-reveal" :style="{ '--qh-index': 1 }">
        <el-form label-position="top" @submit.prevent>
          <el-form-item label="检索方式">
            <el-radio-group v-model="mode">
              <el-radio-button value="job">按岗位</el-radio-button>
              <el-radio-button value="jd">按 JD 文本</el-radio-button>
            </el-radio-group>
          </el-form-item>

          <el-form-item v-if="mode === 'job'" label="选择岗位（仅进行中）">
            <el-select
              v-model="jobId"
              placeholder="选择要找人的岗位"
              style="width: 320px"
              :loading="jobsLoading"
            >
              <el-option v-for="j in jobs" :key="j.job_id" :value="j.job_id" :label="j.title" />
            </el-select>
          </el-form-item>
          <el-form-item v-else label="JD 文本（4-4000 字，仅预览排名，不能发起联系）">
            <el-input
              v-model="jdText"
              type="textarea"
              :rows="4"
              maxlength="4000"
              show-word-limit
              placeholder="粘贴一段 JD，例如：熟悉 Java、Golang，参与服务端研发，要求本科。"
            />
          </el-form-item>

          <div class="filter-row">
            <el-form-item label="专业（精确过滤）">
              <el-input v-model="major" placeholder="如：数据科学与大数据技术" style="width: 240px" />
            </el-form-item>
            <el-form-item label="方向关键词">
              <el-input v-model="direction" placeholder="如：后端" style="width: 180px" />
            </el-form-item>
            <el-form-item label="技能附加筛选（逗号分隔）">
              <el-input v-model="skillsInput" placeholder="如：Java, Golang" style="width: 240px" />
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

      <!-- 错误 / 加载 -->
      <section v-if="error" class="bento-card bento-span-4 state-panel is-error" role="alert">
        <h2>{{ error }}</h2>
        <p>本页不使用示例数字代替真实结果，请稍后重试。</p>
        <el-button type="primary" :loading="searching" @click="onSearch">重试</el-button>
      </section>
      <section v-else-if="searching" class="bento-card bento-span-4 state-panel" role="status">
        <span class="loading-dot" aria-hidden="true" />
        正在按确定性引擎为授权候选人排名…
      </section>

      <!-- 结果区 -->
      <template v-else-if="result">
        <section class="bento-card bento-span-4 meta-line qh-reveal" :style="{ '--qh-index': 2 }">
          <el-tag type="info" size="small">引擎 {{ result.engine_version }}</el-tag>
          <el-tag type="info" size="small">评分 {{ result.score_engine }}</el-tag>
          <el-tag v-if="result.term" type="info" size="small">学期 {{ result.term }}</el-tag>
          <span class="meta-note">{{ result.note }}</span>
        </section>

        <section
          v-for="(item, idx) in result.items"
          :key="item.candidate_key"
          class="bento-card bento-span-4 candidate-card qh-reveal"
          :style="{ '--qh-index': idx + 3 }"
        >
          <div class="candidate-head">
            <span class="candidate-name">{{ item.display_name }}</span>
            <span class="candidate-meta">
              {{ item.college || '—' }} · {{ item.major || '—' }} · {{ item.grade || '—' }}
            </span>
            <el-tag v-if="item.cold_start" type="warning" size="small">冷启动</el-tag>
            <span class="candidate-score">
              综合分 <strong>{{ fmt1(item.final_score) }}</strong>
            </span>
          </div>

          <div class="dims-row">
            <span v-for="(v, k) in item.dims" :key="k" class="dim-item">
              <span class="dim-label">{{ dimLabel(k) }}</span>
              <span class="dim-value">{{ fmt1(v) }}</span>
            </span>
            <span class="dim-item">
              <span class="dim-label">学业成绩</span>
              <span class="dim-value">{{ fmt1(item.academic_score) }}</span>
            </span>
          </div>

          <dl class="tri-list">
            <dt>命中</dt>
            <dd>
              <ul v-if="item['命中']?.length" class="plain-list">
                <li v-for="(h, i) in item['命中']" :key="i">{{ h }}</li>
              </ul>
              <span v-else class="empty-inline">暂无命中项</span>
            </dd>
            <dt>缺口</dt>
            <dd>
              <ul v-if="item['缺口']?.length" class="plain-list">
                <li v-for="(g, i) in item['缺口']" :key="i">{{ g }}</li>
              </ul>
              <span v-else class="empty-inline">暂无缺口项</span>
            </dd>
            <dt>建议</dt>
            <dd>
              <ul v-if="item['建议']?.length" class="plain-list">
                <li v-for="(s, i) in item['建议']" :key="i">{{ s }}</li>
              </ul>
              <span v-else class="empty-inline">暂无建议</span>
            </dd>
          </dl>

          <div v-if="mode === 'job'" class="candidate-actions">
            <el-button size="small" type="primary" plain @click="goDetail(item.candidate_key)">
              查看画像详情
            </el-button>
            <el-tag size="small" :type="item.contact_allowed ? 'success' : 'info'">
              {{ item.contact_allowed ? '已授权联系' : '仅授权查看画像' }}
            </el-tag>
          </div>
        </section>

        <section v-if="!result.items.length" class="bento-card bento-span-4 state-panel" role="status">
          <h2>{{ result.note }}</h2>
          <p>查无如实报：引擎不会用示例候选人或历史快照补位。</p>
        </section>
      </template>

      <section v-else class="bento-card bento-span-4 state-panel" role="status">
        <h2>选择岗位或粘贴 JD 后开始找人</h2>
        <p>候选池只包含学校明确授权的企业候选人，排名由确定性引擎生成。</p>
      </section>
    </div>
  </div>
</template>

<script setup>
// 职责：企业端按岗找人——job_id / jd_text 双模式检索授权候选人。
// 分数、维度、三段式（命中/缺口/建议）与 note 全部原样展示引擎返回，前端不计算数值。
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'

import { listJobs, searchCandidates } from '../api/enterprise'
import RouteHero from '../components/brand/RouteHero.vue'

const route = useRoute()
const router = useRouter()

const DIM_LABELS = {
  major_match: '专业匹配',
  gpa_gate: '成绩门槛',
  skill_cover: '技能覆盖',
  interest_fit: '意向契合',
  soft_skills: '软技能',
  potential: '潜力',
}

const mode = ref('job')
const jobId = ref(null)
const jdText = ref('')
const major = ref('')
const direction = ref('')
const skillsInput = ref('')
const topN = ref(20)

const jobs = ref([])
const jobsLoading = ref(false)
const searching = ref(false)
const error = ref('')
const result = ref(null)

const heroStats = computed(() => [
  { label: '候选人', value: result.value === null ? '—' : result.value.candidate_cnt, tone: 'good' },
  { label: '数据来源', value: '授权池', tone: 'unknown' },
])

// 展示层格式化（项目先例：TeacherDashboard/StudentHome 的 toFixed 用法），不做任何数值计算
function fmt1(value) {
  if (value === null || value === undefined) return '—'
  return Number(value).toFixed(1)
}

function dimLabel(key) {
  return DIM_LABELS[key] || key
}

async function loadJobs() {
  jobsLoading.value = true
  try {
    const { data } = await listJobs({ status: 'open', page: 1, page_size: 100 })
    jobs.value = data.items || []
  } catch {
    jobs.value = []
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
  const tags = skillsInput.value.split(/[,，]/).map(s => s.trim()).filter(Boolean)
  if (tags.length) payload.skill_tags = tags
  return payload
}

async function onSearch() {
  if (mode.value === 'job' && !jobId.value) {
    ElMessage.warning('请先选择岗位')
    return
  }
  if (mode.value === 'jd' && jdText.value.trim().length < 4) {
    ElMessage.warning('JD 文本至少 4 个字')
    return
  }
  searching.value = true
  error.value = ''
  try {
    const { data } = await searchCandidates(buildPayload())
    result.value = data
  } catch (err) {
    result.value = null
    error.value = err?.response?.data?.detail || '候选人检索失败，请稍后重试'
  } finally {
    searching.value = false
  }
}

function goDetail(candidateKey) {
  router.push({
    path: '/enterprise/candidate',
    query: { key: candidateKey, job_id: String(jobId.value) },
  })
}

onMounted(() => {
  // 支持从工作台/岗位管理带 job_id 直达
  const fromQuery = Number(route.query.job_id)
  if (Number.isFinite(fromQuery) && fromQuery >= 1) {
    jobId.value = fromQuery
  }
  loadJobs()
})
</script>

<style scoped>
.filter-row {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 24px;
  align-items: flex-end;
}

.meta-line {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}

.meta-note {
  color: var(--qh-text-sub, #5b6472);
  font-size: 13px;
}

.candidate-card {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.candidate-head {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 10px;
}

.candidate-name {
  font-size: 16px;
  font-weight: 700;
}

.candidate-meta {
  color: var(--qh-text-mute, #8a93a3);
  font-size: 13px;
}

.candidate-score {
  margin-left: auto;
  font-size: 13px;
  color: var(--qh-text-sub, #5b6472);
}

.candidate-score strong {
  font-size: 18px;
  color: #4c6ef5;
}

.dims-row {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 20px;
}

.dim-item {
  display: inline-flex;
  align-items: baseline;
  gap: 6px;
}

.dim-label {
  color: var(--qh-text-mute, #8a93a3);
  font-size: 12px;
}

.dim-value {
  font-size: 14px;
  font-weight: 600;
}

.tri-list {
  display: grid;
  grid-template-columns: 56px 1fr;
  gap: 8px 16px;
  margin: 0;
}

.tri-list dt {
  color: var(--qh-text-mute, #8a93a3);
  font-size: 13px;
}

.tri-list dd {
  margin: 0;
}

.plain-list {
  margin: 0;
  padding-left: 18px;
  font-size: 13px;
  line-height: 1.7;
}

.empty-inline {
  font-size: 13px;
  color: var(--qh-text-mute, #8a93a3);
}

.candidate-actions {
  display: flex;
  align-items: center;
  gap: 10px;
}

.state-panel {
  min-height: 220px;
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  justify-content: center;
  gap: 10px;
  padding: 28px;
  color: var(--qh-text-sub, #5b6472);
}

.state-panel.is-error {
  border-color: rgba(216, 59, 50, 0.4);
}

.state-panel h2 {
  margin: 0;
  font-size: 17px;
  color: var(--qh-text-main, #2b313b);
}

.state-panel.is-error h2 {
  color: #d83b32;
}

.state-panel p {
  margin: 0;
  font-size: 13px;
}

.loading-dot {
  width: 10px;
  height: 10px;
  border: 2px solid #4c6ef5;
  border-right-color: transparent;
  border-radius: 50%;
  animation: ent-spin 800ms linear infinite;
}

@keyframes ent-spin {
  to { transform: rotate(360deg); }
}
</style>
