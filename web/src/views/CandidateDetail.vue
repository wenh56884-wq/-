<template>
  <div class="page bento-page">
    <div class="bento-grid">
      <RouteHero
        class="bento-span-4 hero-slot qh-reveal qh-hero"
        :style="{ '--qh-index': 0 }"
        tone="teacher"
        eyebrow="校企协同 · 候选人画像"
        title="画像与证据只来自授权数据，联系请求由学校或学生处理"
        desc="candidate_key 是不透明令牌，仅作回显；页面不含学号、手机号、邮箱等任何直接标识信息。"
        :stats="heroStats"
      >
        <template #actions>
          <el-button @click="router.back()">返回</el-button>
        </template>
      </RouteHero>

      <section v-if="error" class="bento-card bento-span-4 state-panel is-error" role="alert">
        <h2>{{ error }}</h2>
        <p>本页不使用示例数字代替真实结果，请稍后重试。</p>
        <el-button type="primary" :loading="loading" @click="load">重试</el-button>
      </section>
      <section v-else-if="loading" class="bento-card bento-span-4 state-panel" role="status">
        <span class="loading-dot" aria-hidden="true" />
        正在读取候选人画像…
      </section>

      <template v-else-if="detail">
        <!-- 画像概要 -->
        <section class="bento-card bento-span-2 qh-reveal" :style="{ '--qh-index': 1 }">
          <span class="bento-eyebrow">画像概要</span>
          <h2 class="bento-title">{{ detail.candidate.display_name }}</h2>
          <p class="sub-line">
            {{ detail.candidate.college || '—' }} · {{ detail.candidate.major || '—' }} ·
            {{ detail.candidate.grade || '—' }}
          </p>
          <dl class="kv-list">
            <dt>综合得分</dt>
            <dd>{{ fmt1(detail.candidate.final_score) }}</dd>
            <dt>学业成绩</dt>
            <dd>{{ fmt1(detail.candidate.academic_score) }}</dd>
            <dt>授权级别</dt>
            <dd>{{ detail.candidate.contact_allowed ? '已授权联系' : '仅授权查看画像' }}</dd>
            <dt>候选人令牌</dt>
            <dd class="mono">{{ detail.candidate.candidate_key }}</dd>
          </dl>
          <div class="dims-row">
            <span v-for="(v, k) in detail.candidate.dims" :key="k" class="dim-item">
              <span class="dim-label">{{ dimLabel(k) }}</span>
              <span class="dim-value">{{ fmt1(v) }}</span>
            </span>
          </div>
        </section>

        <!-- 三段式 -->
        <section class="bento-card bento-span-2 qh-reveal" :style="{ '--qh-index': 2 }">
          <span class="bento-eyebrow">岗位匹配证据</span>
          <h2 class="bento-title">命中 · 缺口 · 建议</h2>
          <dl class="tri-list">
            <dt>命中</dt>
            <dd>
              <ul v-if="detail.candidate['命中']?.length" class="plain-list">
                <li v-for="(h, i) in detail.candidate['命中']" :key="i">{{ h }}</li>
              </ul>
              <span v-else class="empty-inline">暂无命中项</span>
            </dd>
            <dt>缺口</dt>
            <dd>
              <ul v-if="detail.candidate['缺口']?.length" class="plain-list">
                <li v-for="(g, i) in detail.candidate['缺口']" :key="i">{{ g }}</li>
              </ul>
              <span v-else class="empty-inline">暂无缺口项</span>
            </dd>
            <dt>建议</dt>
            <dd>
              <ul v-if="detail.candidate['建议']?.length" class="plain-list">
                <li v-for="(s, i) in detail.candidate['建议']" :key="i">{{ s }}</li>
              </ul>
              <span v-else class="empty-inline">暂无建议</span>
            </dd>
          </dl>
        </section>

        <!-- 技能档案与数据来源 -->
        <section class="bento-card bento-span-2 qh-reveal" :style="{ '--qh-index': 3 }">
          <span class="bento-eyebrow">技能档案</span>
          <h2 class="bento-title">已修课程与意向方向</h2>
          <div class="spec-block">
            <span class="spec-label">课程体现的技能</span>
            <span v-if="detail.profile?.skills?.length" class="tag-line">
              <el-tag v-for="s in detail.profile.skills" :key="s" size="small">{{ s }}</el-tag>
            </span>
            <span v-else class="empty-inline">课程记录暂未体现技能</span>
          </div>
          <div class="spec-block">
            <span class="spec-label">意向方向</span>
            <span v-if="detail.profile?.directions?.length" class="tag-line">
              <el-tag v-for="d in detail.profile.directions" :key="d" size="small" type="info">{{ d }}</el-tag>
            </span>
            <span v-else class="empty-inline">暂无意向方向记录</span>
          </div>
        </section>

        <section class="bento-card bento-span-2 qh-reveal" :style="{ '--qh-index': 4 }">
          <span class="bento-eyebrow">证据溯源</span>
          <h2 class="bento-title">数据来源声明</h2>
          <div class="spec-block">
            <span class="spec-label">来源（只列真实存在的来源）</span>
            <span v-if="detail.evidence?.source_labels?.length" class="tag-line">
              <el-tag v-for="s in detail.evidence.source_labels" :key="s" size="small" type="success">{{ s }}</el-tag>
            </span>
            <span v-else class="empty-inline">无可用数据来源</span>
          </div>
          <dl class="kv-list">
            <dt>数据学期</dt>
            <dd>{{ detail.evidence?.term || '—' }}</dd>
            <dt>画像引擎</dt>
            <dd class="mono">{{ detail.evidence?.engine_version || '—' }}</dd>
            <dt>评分引擎</dt>
            <dd class="mono">{{ detail.evidence?.score_engine || '—' }}</dd>
          </dl>
        </section>

        <!-- 联系表单 -->
        <section class="bento-card bento-span-4 qh-reveal" :style="{ '--qh-index': 5 }">
          <span class="bento-eyebrow">发起联系</span>
          <h2 class="bento-title">向学校提交联系请求</h2>
          <p v-if="contactDone" class="contact-note" role="status">{{ contactNote }}</p>
          <template v-else>
            <p v-if="!detail.candidate.contact_allowed" class="contact-note is-muted">
              该候选人授权级别为「仅查看画像」，未授权发起联系，因此不能提交请求。
            </p>
            <el-form v-else label-position="top" @submit.prevent>
              <el-form-item label="联系留言（1-500 字）">
                <el-input
                  v-model="message"
                  type="textarea"
                  :rows="4"
                  maxlength="500"
                  show-word-limit
                  placeholder="简要说明来意与岗位，例如：您好，我们对您在数据方向的表现很感兴趣，希望能进一步沟通。"
                />
              </el-form-item>
              <el-button
                type="primary"
                :disabled="message.trim().length < 1"
                :loading="contacting"
                @click="onContact"
              >
                提交联系请求
              </el-button>
              <p class="hint-line">提交后请求进入学校/学生处理流程，页面不会展示任何联系方式。</p>
            </el-form>
          </template>
        </section>
      </template>
    </div>
  </div>
</template>

<script setup>
// 职责：企业端候选人画像详情——画像、三段式证据、来源声明与联系请求提交。
// 全部数值与文案原样展示后端返回；409 文案不改写，candidate_key 只回显不加工。
import { computed, onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage } from 'element-plus'

import { candidateDetail, contactCandidate } from '../api/enterprise'
import RouteHero from '../components/brand/RouteHero.vue'

const route = useRoute()

const DIM_LABELS = {
  major_match: '专业匹配',
  gpa_gate: '成绩门槛',
  skill_cover: '技能覆盖',
  interest_fit: '意向契合',
  soft_skills: '软技能',
  potential: '潜力',
}

const candidateKey = ref('')
const loading = ref(true)
const error = ref('')
const detail = ref(null)
const message = ref('')
const contacting = ref(false)
const contactDone = ref(false)
const contactNote = ref('')

const heroStats = computed(() => [
  {
    label: '综合得分',
    value: detail.value === null ? '—' : fmt1(detail.value.candidate.final_score),
    tone: 'good',
  },
  { label: '授权级别', value: detail.value?.candidate?.contact_allowed ? '可联系' : '仅画像' },
])

// 展示层格式化（项目先例），不做任何数值计算
function fmt1(value) {
  if (value === null || value === undefined) return '—'
  return Number(value).toFixed(1)
}

function dimLabel(key) {
  return DIM_LABELS[key] || key
}

async function load() {
  loading.value = true
  error.value = ''
  try {
    const { data } = await candidateDetail(candidateKey.value, { job_id: jobId.value })
    detail.value = data
  } catch (err) {
    detail.value = null
    error.value = err?.response?.data?.detail || '候选人画像读取失败，请稍后重试'
  } finally {
    loading.value = false
  }
}

async function onContact() {
  contacting.value = true
  try {
    const { data } = await contactCandidate(candidateKey.value, {
      jobId: jobId.value,
      message: message.value.trim(),
    })
    contactDone.value = true
    contactNote.value = data.note || '联系请求已创建'
    ElMessage.success(contactNote.value)
  } catch (err) {
    // 409 文案（岗位已关闭 / 重复提交）由后端裁决，原样展示不改写
    ElMessage.error(err?.response?.data?.detail || '联系请求提交失败，请稍后重试')
  } finally {
    contacting.value = false
  }
}

const jobId = ref(0)

onMounted(() => {
  candidateKey.value = String(route.query.key || '')
  jobId.value = Number(route.query.job_id)
  if (!candidateKey.value || !Number.isFinite(jobId.value) || jobId.value < 1) {
    loading.value = false
    error.value = '缺少候选人令牌或岗位编号，请从「按岗找人」结果页进入'
    return
  }
  load()
})
</script>

<style scoped>
.sub-line {
  margin: 4px 0 14px;
  color: var(--qh-text-mute, #8a93a3);
  font-size: 13px;
}

.kv-list {
  display: grid;
  grid-template-columns: auto 1fr;
  gap: 8px 16px;
  margin: 0 0 14px;
}

.kv-list dt {
  color: var(--qh-text-mute, #8a93a3);
  font-size: 13px;
}

.kv-list dd {
  margin: 0;
  font-size: 14px;
  font-weight: 600;
  word-break: break-all;
}

.mono {
  font-family: ui-monospace, Consolas, monospace;
  font-weight: 400;
  font-size: 12px;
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

.spec-block {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 8px;
  margin-bottom: 12px;
}

.spec-label {
  color: var(--qh-text-mute, #8a93a3);
  font-size: 13px;
}

.tag-line {
  display: inline-flex;
  flex-wrap: wrap;
  gap: 4px;
}

.empty-inline {
  font-size: 13px;
  color: var(--qh-text-mute, #8a93a3);
}

.contact-note {
  margin: 0 0 10px;
  font-size: 14px;
  color: #1f7a3d;
}

.contact-note.is-muted {
  color: var(--qh-text-sub, #5b6472);
}

.hint-line {
  margin: 10px 0 0;
  color: var(--qh-text-mute, #8a93a3);
  font-size: 12px;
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
