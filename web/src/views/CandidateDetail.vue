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
          <el-button @click="router.back()">返回列表</el-button>
        </template>
      </RouteHero>

      <StatePanel
        v-if="error"
        class="bento-span-4"
        :variant="errorStatus === 403 ? 'forbidden' : errorStatus === 409 ? 'conflict' : 'error'"
        :code="errorStatus ? `HTTP ${errorStatus}` : ''"
        :title="error"
        desc="本页不使用示例数字代替真实结果，请确认候选人授权或返回按岗找人。"
        :retryable="hasValidParams"
        :retrying="loading"
        @retry="load"
      >
        <template v-if="!hasValidParams" #actions>
          <el-button type="primary" @click="router.push('/enterprise/talent')">去按岗找人</el-button>
        </template>
      </StatePanel>

      <StatePanel
        v-else-if="loading"
        class="bento-span-4"
        variant="loading"
        title="正在读取授权候选人多维画像与证据溯源…"
      />

      <template v-else-if="detail">
        <!-- 画像概要 -->
        <section class="bento-card bento-span-2 qh-reveal" :style="{ '--qh-index': 1 }">
          <div class="dossier-top">
            <div>
              <span class="bento-eyebrow">CANDIDATE DOSSIER · 画像概要</span>
              <h2 class="bento-title">{{ detail.candidate.display_name || '—' }}</h2>
              <p class="sub-line">
                {{ detail.candidate.college || '—' }} · {{ detail.candidate.major || '—' }} · {{ detail.candidate.grade || '—' }}
              </p>
            </div>
            <el-tag :type="detail.candidate.contact_allowed ? 'success' : 'info'" effect="dark" size="small">
              {{ detail.candidate.contact_allowed ? '已授权联系' : '仅授权查看画像' }}
            </el-tag>
          </div>

          <div class="score-summary">
            <div class="score-tile is-primary">
              <span>综合得分</span>
              <b>{{ displayScore(detail.candidate.final_score) }}</b>
            </div>
            <div class="score-tile">
              <span>学业成绩</span>
              <b>{{ displayScore(detail.candidate.academic_score) }}</b>
            </div>
          </div>

          <div class="token-line">
            <span>候选人令牌</span>
            <code>{{ detail.candidate.candidate_key }}</code>
          </div>

          <div class="dims-list">
            <div v-for="(v, k) in detail.candidate.dims" :key="k" class="dim-row">
              <span class="dim-label">{{ dimLabel(k) }}</span>
              <span class="dim-value">{{ displayScore(v) }}</span>
            </div>
          </div>
        </section>

        <!-- 三段式证据 -->
        <section class="bento-card bento-span-2 qh-reveal" :style="{ '--qh-index': 2 }">
          <span class="bento-eyebrow">EVIDENCE MATRIX · 岗位匹配证据</span>
          <h2 class="bento-title">命中 · 缺口 · 建议</h2>
          <div class="tri-stack">
            <div class="tri-box is-hit">
              <h4>命中</h4>
              <ul v-if="detail.candidate['命中']?.length" class="plain-list">
                <li v-for="(h, i) in detail.candidate['命中']" :key="i">{{ h }}</li>
              </ul>
              <span v-else class="empty-inline">暂无命中项</span>
            </div>
            <div class="tri-box is-gap">
              <h4>缺口</h4>
              <ul v-if="detail.candidate['缺口']?.length" class="plain-list">
                <li v-for="(g, i) in detail.candidate['缺口']" :key="i">{{ g }}</li>
              </ul>
              <span v-else class="empty-inline">暂无缺口项</span>
            </div>
            <div class="tri-box is-advice">
              <h4>建议</h4>
              <ul v-if="detail.candidate['建议']?.length" class="plain-list">
                <li v-for="(s, i) in detail.candidate['建议']" :key="i">{{ s }}</li>
              </ul>
              <span v-else class="empty-inline">暂无建议</span>
            </div>
          </div>
        </section>

        <!-- 技能档案 -->
        <section class="bento-card bento-span-2 qh-reveal" :style="{ '--qh-index': 3 }">
          <span class="bento-eyebrow">SKILL PROFILE · 技能档案</span>
          <h2 class="bento-title">已修课程与意向方向</h2>
          <div class="spec-block">
            <span class="spec-label">课程体现的技能</span>
            <div v-if="detail.profile?.skills?.length" class="tag-line">
              <el-tag v-for="s in detail.profile.skills" :key="s" size="small" type="primary" effect="light">{{ s }}</el-tag>
            </div>
            <span v-else class="empty-inline">课程记录暂未体现技能</span>
          </div>
          <div class="spec-block">
            <span class="spec-label">意向方向</span>
            <div v-if="detail.profile?.directions?.length" class="tag-line">
              <el-tag v-for="d in detail.profile.directions" :key="d" size="small" type="info">{{ d }}</el-tag>
            </div>
            <span v-else class="empty-inline">暂无意向方向记录</span>
          </div>
        </section>

        <!-- 数据来源声明 -->
        <section class="bento-card bento-span-2 qh-reveal" :style="{ '--qh-index': 4 }">
          <span class="bento-eyebrow">PROVENANCE · 证据溯源</span>
          <h2 class="bento-title">数据来源与引擎版本</h2>
          <div class="spec-block">
            <span class="spec-label">真实数据来源</span>
            <div v-if="detail.evidence?.source_labels?.length" class="tag-line">
              <el-tag v-for="s in detail.evidence.source_labels" :key="s" size="small" type="success">{{ s }}</el-tag>
            </div>
            <span v-else class="empty-inline">无可用数据来源</span>
          </div>
          <div class="prov-grid">
            <div class="prov-tile">
              <span>数据学期</span>
              <b>{{ detail.evidence?.term || '—' }}</b>
            </div>
            <div class="prov-tile">
              <span>画像引擎</span>
              <code>{{ detail.evidence?.engine_version || '—' }}</code>
            </div>
            <div class="prov-tile">
              <span>评分引擎</span>
              <code>{{ detail.evidence?.score_engine || '—' }}</code>
            </div>
          </div>
        </section>

        <!-- 发起联系 -->
        <section class="bento-card bento-span-4 qh-reveal" :style="{ '--qh-index': 5 }">
          <span class="bento-eyebrow">CONTACT WORKFLOW · 发起联系</span>
          <h2 class="bento-title">向学校提交联系请求</h2>

          <StatePanel
            v-if="statusError"
            style="margin: 12px 0"
            :variant="statusErrorStatus === 403 ? 'forbidden' : statusErrorStatus === 409 ? 'conflict' : 'error'"
            compact
            :code="statusErrorStatus ? `HTTP ${statusErrorStatus}` : ''"
            :title="statusError"
            desc="联系状态回查失败，可重试回查；本页其余数据不受影响。"
            retryable
            :retrying="statusLoading"
            retry-text="重试回查"
            @retry="loadContactStatus"
          />

          <template v-if="contactDone">
            <StatePanel
              variant="empty"
              compact
              :title="contactNote"
              desc="联系请求已持久化记录，学校或学生可在后续流程中查看并处理。"
            >
              <template #actions>
                <el-button :loading="statusLoading" @click="loadContactStatus">刷新联系状态</el-button>
              </template>
            </StatePanel>

            <dl v-if="contactState?.has_contact" class="contact-status-line">
              <div>
                <dt>请求编号</dt>
                <dd>{{ displayScore(contactState.request_id) }}</dd>
              </div>
              <div>
                <dt>状态</dt>
                <dd>{{ contactState.status || '—' }}</dd>
              </div>
              <div>
                <dt>创建时间</dt>
                <dd>{{ contactState.created_at || '—' }}</dd>
              </div>
              <div>
                <dt>处理时间</dt>
                <dd>{{ contactState.handled_at || '—' }}</dd>
              </div>
            </dl>
          </template>

          <StatePanel
            v-else-if="!detail.candidate.contact_allowed"
            variant="forbidden"
            compact
            code="授权范围限制"
            title="当前授权级别为「仅查看画像」"
            desc="该候选人未授权发起联系请求，因此不能提交联系申请。"
          />

          <template v-else>
            <StatePanel
              v-if="contactError"
              style="margin: 12px 0"
              :variant="contactErrorStatus === 403 ? 'forbidden' : contactErrorStatus === 409 ? 'conflict' : 'error'"
              compact
              :code="contactErrorStatus ? `HTTP ${contactErrorStatus}` : ''"
              :title="contactError"
              desc="以上说明由后端确定性规则裁决并原样展示。"
            >
              <template #actions>
                <el-button :loading="statusLoading" @click="loadContactStatus">刷新联系状态</el-button>
              </template>
            </StatePanel>

            <el-form label-position="top" class="contact-form" @submit.prevent>
              <el-form-item label="联系留言（1–500 字）" :error="messageError">
                <el-input
                  v-model="message"
                  type="textarea"
                  :rows="4"
                  maxlength="500"
                  show-word-limit
                  placeholder="简要说明来意与岗位，例如：您好，我们对您在数据方向的表现很感兴趣，希望能进一步沟通。"
                  @input="messageError = ''; contactError = ''; contactErrorStatus = 0"
                />
              </el-form-item>
              <div class="contact-actions">
                <el-button type="primary" :loading="contacting" @click="onContact">
                  提交联系请求
                </el-button>
                <span class="hint-line">提交后请求进入学校/学生处理流程，页面不会展示任何联系方式。</span>
              </div>
            </el-form>
          </template>
        </section>
      </template>
    </div>
  </div>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus/es/components/message/index.mjs'

import { candidateDetail, contactCandidate, contactStatus } from '../api/enterprise'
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

const candidateKey = ref('')
const loading = ref(true)
const error = ref('')
const errorStatus = ref(0)
const detail = ref(null)
const message = ref('')
const messageError = ref('')
const contacting = ref(false)
const contactDone = ref(false)
const contactNote = ref('')
const contactError = ref('')
const contactErrorStatus = ref(0)
// 联系状态回查结果：后端原样返回（status/created_at/handled_at/request_id），前端不改写
const contactState = ref(null)
const statusLoading = ref(false)
const statusError = ref('')
const statusErrorStatus = ref(0)
const jobId = ref(0)
const hasValidParams = computed(() => Boolean(candidateKey.value && Number.isFinite(jobId.value) && jobId.value >= 1))

const heroStats = computed(() => [
  {
    label: '综合得分',
    value: detail.value === null ? '—' : displayScore(detail.value?.candidate?.final_score),
    tone: 'good'
  },
  {
    label: '授权级别',
    value: detail.value === null ? '—' : detail.value?.candidate?.contact_allowed ? '可联系' : '仅画像'
  }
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

async function load() {
  loading.value = true
  error.value = ''
  errorStatus.value = 0
  try {
    const { data } = await candidateDetail(candidateKey.value, { job_id: jobId.value })
    detail.value = data
  } catch (err) {
    detail.value = null
    errorStatus.value = err?.response?.status || 0
    error.value = errorMessage(err, '候选人画像读取失败，请稍后重试')
  } finally {
    loading.value = false
  }
}

// 联系状态回查：后端按企业身份 + 租户隔离裁决，前端只原样展示状态与时间
async function loadContactStatus() {
  if (!candidateKey.value || !Number.isFinite(jobId.value) || jobId.value < 1) return
  statusLoading.value = true
  statusError.value = ''
  statusErrorStatus.value = 0
  try {
    const { data } = await contactStatus(candidateKey.value, { job_id: jobId.value })
    contactState.value = data
    if (data?.has_contact) {
      contactDone.value = true
      contactNote.value = data.note || '联系请求已创建，待学校或学生处理'
    }
  } catch (err) {
    statusErrorStatus.value = err?.response?.status || 0
    statusError.value = errorMessage(err, '联系状态回查失败，请稍后重试')
  } finally {
    statusLoading.value = false
  }
}

async function onContact() {
  if (contacting.value) return
  if (message.value.trim().length < 1) {
    messageError.value = '请填写联系留言'
    return
  }
  contacting.value = true
  contactError.value = ''
  contactErrorStatus.value = 0
  try {
    const { data } = await contactCandidate(candidateKey.value, {
      jobId: jobId.value,
      message: message.value.trim()
    })
    contactDone.value = true
    contactNote.value = data.note || '联系请求已创建，待学校或学生处理'
    ElMessage.success(contactNote.value)
    // 提交成功后立即回查：以库内记录为准展示状态，不依赖本地提交结果
    await loadContactStatus()
  } catch (err) {
    const status = err?.response?.status || 0
    const messageText = errorMessage(err, '联系请求提交失败，请稍后重试')
    if (status === 409) {
      // 409 既可能是「已对该岗位发起过联系请求」，也可能是「岗位已关闭」：
      // 不靠文案猜测，一律回查联系状态，由后端记录裁决。
      await loadContactStatus()
      if (contactState.value?.has_contact) {
        contactDone.value = true
        contactNote.value = contactState.value.note || messageText
        contactError.value = ''
        contactErrorStatus.value = 0
      } else {
        contactErrorStatus.value = status
        contactError.value = messageText
      }
    } else {
      contactErrorStatus.value = status
      contactError.value = messageText
    }
  } finally {
    contacting.value = false
  }
}

onMounted(async () => {
  candidateKey.value = String(route.query.key || '')
  jobId.value = Number(route.query.job_id)
  if (!candidateKey.value || !Number.isFinite(jobId.value) || jobId.value < 1) {
    loading.value = false
    error.value = '缺少候选人令牌或岗位编号，请从「按岗找人」结果页进入'
    return
  }
  await load()
  // 画像可读才回查联系状态：进页面即可看到已提交请求的最新状态，可随时刷新
  if (!error.value) {
    loadContactStatus()
  }
})
</script>

<style scoped>
.dossier-top {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}

.sub-line {
  margin: 4px 0 0;
  color: var(--qh-text-sub);
  font-size: 13.5px;
}

.score-summary {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
  margin-top: 14px;
}

.score-tile {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: 12px 14px;
  border-radius: 12px;
  background: #f8fafd;
  border: 1px solid var(--qh-border);
}

.score-tile.is-primary {
  background: linear-gradient(135deg, #eaf0ff 0%, #e6f7f5 100%);
  border-color: #c5d6fb;
}

.score-tile span {
  font-size: 12px;
  color: var(--qh-text-mute);
}

.score-tile b {
  font-family: var(--cf-font-mono);
  font-size: 24px;
  font-weight: 750;
  color: var(--qh-text);
}

.token-line {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
  margin-top: 12px;
  padding: 8px 12px;
  border-radius: 10px;
  background: #f8fafd;
  border: 1px solid var(--qh-border);
  font-size: 12.5px;
  color: var(--qh-text-mute);
}

.token-line code {
  font-family: var(--cf-font-mono);
  font-size: 12px;
  color: var(--qh-text);
  word-break: break-all;
}

.dims-list {
  display: flex;
  flex-direction: column;
  gap: 9px;
  margin-top: 14px;
}

.dim-row {
  display: grid;
  grid-template-columns: 1fr auto;
  align-items: center;
  gap: 10px;
}

.dim-label {
  font-size: 12.5px;
  color: var(--qh-text-sub);
}

.dim-value {
  text-align: right;
  font-family: var(--cf-font-mono);
  font-size: 13px;
  font-weight: 700;
  color: var(--qh-text);
}

.tri-stack {
  display: flex;
  flex-direction: column;
  gap: 10px;
  margin-top: 14px;
}

.tri-box {
  padding: 12px 14px;
  border-radius: 12px;
  border: 1px solid var(--qh-border);
  background: #f8fafd;
}

.tri-box.is-hit { background: #f2fbf9; border-color: #cdebe6; }
.tri-box.is-gap { background: #fffcf3; border-color: #fae3af; }

.tri-box h4 {
  margin: 0 0 6px;
  font-size: 13px;
  font-weight: 700;
}

.tri-box.is-hit h4 { color: #0f766e; }
.tri-box.is-gap h4 { color: #b45309; }
.tri-box.is-advice h4 { color: var(--qh-primary); }

.plain-list {
  margin: 0;
  padding-left: 16px;
  font-size: 13px;
  line-height: 1.65;
  color: var(--qh-text-sub);
}

.spec-block {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin-top: 14px;
}

.spec-label {
  font-size: 13px;
  font-weight: 650;
  color: var(--qh-text-sub);
}

.tag-line {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.prov-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 10px;
  margin-top: 16px;
}

.prov-tile {
  display: flex;
  flex-direction: column;
  gap: 3px;
  padding: 10px 12px;
  border-radius: 10px;
  background: #f8fafd;
  border: 1px solid var(--qh-border);
}

.prov-tile span {
  font-size: 11.5px;
  color: var(--qh-text-mute);
}

.prov-tile b,
.prov-tile code {
  font-family: var(--cf-font-mono);
  font-size: 12.5px;
  font-weight: 650;
  color: var(--qh-text);
  word-break: break-word;
}

.empty-inline {
  font-size: 12.5px;
  color: var(--qh-text-mute);
}

.contact-form {
  margin-top: 14px;
}

.contact-status-line {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 10px;
  margin: 12px 0 0;
}

.contact-status-line div {
  padding: 10px 12px;
  border-radius: 10px;
  background: #f8fafd;
  border: 1px solid var(--qh-border);
}

.contact-status-line dt {
  font-size: 11.5px;
  color: var(--qh-text-mute);
}

.contact-status-line dd {
  margin: 3px 0 0;
  font-family: var(--cf-font-mono);
  font-size: 12.5px;
  font-weight: 650;
  color: var(--qh-text);
  word-break: break-all;
}

.contact-actions {
  display: flex;
  align-items: center;
  gap: 14px;
  flex-wrap: wrap;
}

.hint-line {
  font-size: 12.5px;
  color: var(--qh-text-mute);
}

@media (max-width: 700px) {
  .prov-grid {
    grid-template-columns: 1fr;
  }

  .contact-status-line {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
</style>
