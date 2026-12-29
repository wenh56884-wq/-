<template>
  <div class="page bento-page">
    <div class="bento-grid">
      <RouteHero
        class="bento-span-4 hero-slot qh-reveal qh-hero"
        :style="{ '--qh-index': 0 }"
        tone="teacher"
        eyebrow="校企协同 · 岗位管理"
        title="发布岗位：JD 由规则引擎解析，门槛双口径互不换算"
        desc="百分制「平均分」进入成绩门槛，绩点仅作展示并给出说明；解析结果全部来自确定性规则，不经任何模型生成。"
        :stats="[{ label: '解析口径', value: '双口径', tone: 'good' }]"
      >
        <template #actions>
          <el-button @click="router.push('/enterprise')">返回工作台</el-button>
        </template>
      </RouteHero>

      <!-- 创建成功回执（置顶突出反馈） -->
      <section v-if="created" class="bento-card bento-span-4 created-card qh-reveal" :style="{ '--qh-index': 1 }">
        <div class="created-head">
          <div>
            <span class="created-badge">岗位已发布 · 可立即按岗找人</span>
            <h2 class="created-title">{{ created.title || '—' }}</h2>
            <p class="created-line">
              岗位编号 <code>#{{ created.job_id }}</code> · 当前状态
              <el-tag size="small" :type="created.status === 'open' ? 'success' : 'info'" effect="dark">
                {{ created.status === 'open' ? '进行中' : created.status || '—' }}
              </el-tag>
            </p>
          </div>
          <div class="action-line">
            <el-button type="primary" @click="goTalent(created.job_id)">按此岗位找人 ↗</el-button>
            <el-button @click="resetForm">继续发布新岗位</el-button>
          </div>
        </div>
      </section>

      <!-- 左：JD 编辑器 -->
      <section class="bento-card bento-span-2 qh-reveal" :style="{ '--qh-index': 2 }">
        <span class="bento-eyebrow">STEP 01 · 岗位与 JD 录入</span>
        <h2 class="bento-title">新建企业岗位</h2>
        <p class="bento-sub">支持先预览规则解析结果，再确认发布到授权匹配池。</p>

        <el-form label-position="top" class="job-form" @submit.prevent>
          <el-form-item label="岗位名称（2–200 字）" :error="formErrors.title">
            <el-input
              v-model="title"
              maxlength="200"
              show-word-limit
              placeholder="如：Java 后端开发工程师"
              @input="formErrors.title = ''"
            />
          </el-form-item>

          <el-form-item label="岗位描述 JD（4–4000 字）" :error="formErrors.jdText">
            <el-input
              v-model="jdText"
              type="textarea"
              :rows="10"
              maxlength="4000"
              show-word-limit
              placeholder="粘贴完整 JD 文本，例如：熟悉 Java、Golang，参与服务端研发，要求绩点 3.2 以上，本科。"
              @input="formErrors.jdText = ''"
            />
          </el-form-item>

          <div class="action-line">
            <el-button :loading="parsing" @click="onParse">
              解析 JD（预览）
            </el-button>
            <el-button type="primary" :loading="creating" @click="onCreate">
              确认创建岗位
            </el-button>
          </div>
          <p class="hint-line">创建时后端规则引擎会重新解析 JD 并持久化入库，预览仅作实时核验参考。</p>
        </el-form>

        <StatePanel
          v-if="createError"
          class="create-error"
          :variant="createErrorStatus === 403 ? 'forbidden' : createErrorStatus === 409 ? 'conflict' : 'error'"
          compact
          :code="createErrorStatus ? `HTTP ${createErrorStatus}` : ''"
          :title="createError"
          desc="岗位未创建，请按提示修正后重试。"
          :retryable="createErrorStatus !== 403"
          :retrying="creating"
          retry-text="重试创建"
          @retry="onCreate"
        />
      </section>

      <!-- 右：规则引擎解析蓝图 -->
      <section class="bento-card bento-span-2 blueprint-card qh-reveal" :style="{ '--qh-index': 3 }">
        <span class="bento-eyebrow">STEP 02 · 规则解析蓝图</span>
        <h2 class="bento-title">JD 解析预览</h2>

        <StatePanel
          v-if="parseError"
          :variant="parseErrorStatus === 403 ? 'forbidden' : parseErrorStatus === 409 ? 'conflict' : 'error'"
          compact
          :code="parseErrorStatus ? `HTTP ${parseErrorStatus}` : ''"
          :title="parseError"
          desc="请检查文本内容或网络连接后重新解析。"
          retryable
          :retrying="parsing"
          retry-text="重新解析"
          @retry="onParse"
        />

        <template v-else-if="parsed">
          <div class="spec-grid">
            <div class="spec-tile">
              <span>识别方向</span>
              <b>{{ parsed.direction || '未识别' }}</b>
            </div>
            <div class="spec-tile">
              <span>学历要求</span>
              <b>{{ parsed.education || '未在 JD 中提及' }}</b>
            </div>
            <div class="spec-tile is-highlight">
              <span>成绩门槛（百分制平均分）</span>
              <b>{{ parsed.min_academic_score == null ? '未提及' : parsed.min_academic_score }}</b>
            </div>
            <div class="spec-tile">
              <span>绩点门槛（仅作展示）</span>
              <b>{{ parsed.min_gpa == null ? '未提及' : parsed.min_gpa }}</b>
            </div>
          </div>

          <div class="spec-block">
            <span class="spec-label">提取的技能标签</span>
            <div v-if="parsed.skill_tags?.length" class="tag-line">
              <el-tag v-for="t in parsed.skill_tags" :key="t" size="small" type="primary" effect="light">{{ t }}</el-tag>
            </div>
            <span v-else class="empty-inline">JD 中未识别到技能词</span>
          </div>

          <div class="spec-block">
            <span class="spec-label">规则口径提示与说明</span>
            <ul v-if="parsed.warnings?.length" class="warn-list">
              <li v-for="(w, i) in parsed.warnings" :key="i">{{ w }}</li>
            </ul>
            <span v-else class="empty-inline is-ok">未触发解析告警</span>
          </div>
        </template>

        <div v-else class="blueprint-placeholder">
          <div class="bp-icon" aria-hidden="true">
            <svg viewBox="0 0 24 24"><path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8zM14 3v5h5M9 13h6M9 17h4" /></svg>
          </div>
          <h3>等待解析 JD 文本</h3>
          <p>在左侧粘贴至少 4 字的 JD 描述并点击「解析 JD（预览）」，系统将按确定性词表抽取方向、技能标签与双口径成绩门槛。</p>
        </div>
      </section>
    </div>
  </div>
</template>

<script setup>
import { reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus/es/components/message/index.mjs'

import { createJob, parseJd } from '../api/enterprise'
import { errorMessage } from '../api/http'
import RouteHero from '../components/brand/RouteHero.vue'
import StatePanel from '../components/common/StatePanel.vue'

const router = useRouter()

const title = ref('')
const jdText = ref('')
const formErrors = reactive({ title: '', jdText: '' })
const parsing = ref(false)
const creating = ref(false)
const parseError = ref('')
const parseErrorStatus = ref(0)
const createError = ref('')
const createErrorStatus = ref(0)
const parsed = ref(null)
const created = ref(null)

function validateJd() {
  const len = jdText.value.trim().length
  if (len < 4) {
    formErrors.jdText = 'JD 描述至少需要 4 个有效字符'
    return false
  }
  formErrors.jdText = ''
  return true
}

function validateCreate() {
  const okTitle = title.value.trim().length >= 2
  formErrors.title = okTitle ? '' : '岗位名称至少需要 2 个字符'
  const okJd = validateJd()
  return okTitle && okJd
}

async function onParse() {
  parseError.value = ''
  parseErrorStatus.value = 0
  parsed.value = null
  if (!validateJd()) return
  parsing.value = true
  try {
    const { data } = await parseJd(jdText.value)
    // warnings 在响应顶层（与 parsed_jd 平级），不是 parsed_jd 的字段；
    // 这里原样合并展示，避免后端告警被静默丢掉。
    parsed.value = {
      ...(data.parsed_jd || {}),
      warnings: Array.isArray(data.warnings) ? data.warnings : []
    }
    createError.value = ''
    createErrorStatus.value = 0
  } catch (err) {
    parseErrorStatus.value = err?.response?.status || 0
    parseError.value = errorMessage(err, 'JD 解析失败，请稍后重试')
  } finally {
    parsing.value = false
  }
}

async function onCreate() {
  createError.value = ''
  createErrorStatus.value = 0
  if (!validateCreate()) return
  creating.value = true
  try {
    const { data } = await createJob({ title: title.value.trim(), jdText: jdText.value.trim() })
    created.value = data
    parseError.value = ''
    parseErrorStatus.value = 0
    ElMessage.success('岗位已创建')
  } catch (err) {
    createErrorStatus.value = err?.response?.status || 0
    createError.value = errorMessage(err, '岗位创建失败，请稍后重试')
  } finally {
    creating.value = false
  }
}

function resetForm() {
  created.value = null
  parsed.value = null
  parseError.value = ''
  parseErrorStatus.value = 0
  createError.value = ''
  createErrorStatus.value = 0
  formErrors.title = ''
  formErrors.jdText = ''
  title.value = ''
  jdText.value = ''
}

function goTalent(jobId) {
  router.push({ path: '/enterprise/talent', query: { job_id: String(jobId) } })
}
</script>

<style scoped>
.job-form {
  margin-top: 16px;
}

.action-line {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  margin-top: 4px;
}

.hint-line {
  margin: 10px 0 0;
  color: var(--qh-text-mute);
  font-size: 12.5px;
}

.create-error {
  margin-top: 14px;
}

.created-card {
  border-color: rgba(13, 148, 136, 0.42);
  background: linear-gradient(120deg, #f0fdfa 0%, #ffffff 48%);
}

.created-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  flex-wrap: wrap;
}

.created-badge {
  display: inline-block;
  padding: 2px 10px;
  border-radius: 999px;
  background: var(--qh-teal);
  color: #ffffff;
  font-size: 11.5px;
  font-weight: 650;
}

.created-title {
  margin: 8px 0 4px;
  font-size: 20px;
  font-weight: 700;
  color: var(--qh-text);
}

.created-line {
  margin: 0;
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 13.5px;
  color: var(--qh-text-sub);
}

.created-line code {
  padding: 2px 7px;
  border-radius: 6px;
  background: #eaf0ff;
  color: var(--qh-primary);
  font-family: var(--cf-font-mono);
  font-weight: 650;
}

.blueprint-card {
  display: flex;
  flex-direction: column;
}

.spec-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
  margin-top: 16px;
  margin-bottom: 18px;
}

.spec-tile {
  display: flex;
  flex-direction: column;
  gap: 3px;
  padding: 12px 14px;
  border-radius: 12px;
  background: #f8fafd;
  border: 1px solid var(--qh-border);
}

.spec-tile.is-highlight {
  background: #f0f5ff;
  border-color: #c5d6fb;
}

.spec-tile span {
  font-size: 12px;
  color: var(--qh-text-mute);
}

.spec-tile b {
  font-size: 15px;
  font-weight: 700;
  color: var(--qh-text);
}

.spec-block {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin-bottom: 16px;
}

.spec-label {
  color: var(--qh-text-sub);
  font-size: 13px;
  font-weight: 650;
}

.tag-line {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.warn-list {
  margin: 0;
  padding: 10px 14px 10px 28px;
  border-radius: 10px;
  background: #fffbeb;
  border: 1px solid #fde68a;
  font-size: 13px;
  line-height: 1.65;
  color: #b45309;
}

.empty-inline {
  font-size: 13px;
  color: var(--qh-text-mute);
}

.empty-inline.is-ok {
  color: var(--qh-teal);
}

.blueprint-placeholder {
  flex: 1;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  text-align: center;
  padding: 36px 20px;
  margin-top: 14px;
  border-radius: 14px;
  border: 1px dashed var(--qh-border-strong);
  background: #f8fafd;
}

.bp-icon {
  width: 44px;
  height: 44px;
  border-radius: 12px;
  background: #eaf0ff;
  color: var(--qh-primary);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  margin-bottom: 10px;
}

.bp-icon svg {
  width: 22px;
  height: 22px;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.8;
}

.blueprint-placeholder h3 {
  margin: 0 0 6px;
  font-size: 15.5px;
  font-weight: 650;
  color: var(--qh-text);
}

.blueprint-placeholder p {
  margin: 0;
  font-size: 13px;
  color: var(--qh-text-sub);
  max-width: 38ch;
  line-height: 1.6;
}

@media (max-width: 640px) {
  .spec-grid {
    grid-template-columns: 1fr;
  }
}
</style>
