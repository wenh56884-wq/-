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

      <!-- 创建表单 -->
      <section class="bento-card bento-span-2 qh-reveal" :style="{ '--qh-index': 1 }">
        <span class="bento-eyebrow">第一步 · 填写 JD 与岗位名称</span>
        <h2 class="bento-title">新建企业岗位</h2>
        <el-form label-position="top" @submit.prevent>
          <el-form-item label="岗位名称（2-200 字）">
            <el-input v-model="title" maxlength="200" show-word-limit placeholder="如：Java 后端开发工程师" />
          </el-form-item>
          <el-form-item label="岗位描述 JD（4-4000 字）">
            <el-input
              v-model="jdText"
              type="textarea"
              :rows="10"
              maxlength="4000"
              show-word-limit
              placeholder="粘贴完整 JD 文本，例如：熟悉 Java、Golang，参与服务端研发，要求绩点 3.2 以上，本科。"
            />
          </el-form-item>
          <div class="action-line">
            <el-button :disabled="jdText.trim().length < 4" :loading="parsing" @click="onParse">
              解析 JD（预览）
            </el-button>
            <el-button
              type="primary"
              :disabled="title.trim().length < 2 || jdText.trim().length < 4"
              :loading="creating"
              @click="onCreate"
            >
              创建岗位
            </el-button>
          </div>
          <p class="hint-line">创建时后端会重新解析 JD，预览仅作参考。</p>
        </el-form>
      </section>

      <!-- 解析结果预览 -->
      <section class="bento-card bento-span-2 qh-reveal" :style="{ '--qh-index': 2 }">
        <span class="bento-eyebrow">第二步 · 规则解析结果</span>
        <h2 class="bento-title">JD 解析预览</h2>

        <div v-if="parseError" class="empty-inline is-error" role="alert">{{ parseError }}</div>

        <template v-else-if="parsed">
          <dl class="spec-list">
            <dt>方向</dt>
            <dd>{{ parsed.direction || '—' }}</dd>
            <dt>学历要求</dt>
            <dd>{{ parsed.education || '未在 JD 中提及' }}</dd>
            <dt>成绩门槛（百分制）</dt>
            <dd>{{ parsed.min_academic_score === null ? '未提及' : parsed.min_academic_score }}</dd>
            <dt>绩点门槛（仅展示）</dt>
            <dd>{{ parsed.min_gpa === null ? '未提及' : parsed.min_gpa }}</dd>
          </dl>
          <div class="spec-block">
            <span class="spec-label">技能要求</span>
            <span v-if="parsed.skill_tags?.length" class="tag-line">
              <el-tag v-for="t in parsed.skill_tags" :key="t" size="small">{{ t }}</el-tag>
            </span>
            <span v-else class="empty-inline">JD 中未识别到技能词</span>
          </div>
          <div class="spec-block">
            <span class="spec-label">解析说明</span>
            <ul v-if="parsed.warnings?.length" class="warn-list">
              <li v-for="(w, i) in parsed.warnings" :key="i">{{ w }}</li>
            </ul>
            <span v-else class="empty-inline">无解析警告</span>
          </div>
        </template>

        <p v-else class="empty-inline">先在左侧粘贴 JD（≥4 字）并点击「解析 JD（预览）」，这里会显示规则引擎的解析结果。</p>
      </section>

      <!-- 创建成功回执 -->
      <section v-if="created" class="bento-card bento-span-4 created-card qh-reveal" :style="{ '--qh-index': 3 }">
        <span class="bento-eyebrow">创建成功</span>
        <h2 class="bento-title">{{ created.title }}</h2>
        <p class="created-line">
          岗位编号 {{ created.job_id }} · 状态 {{ created.status === 'open' ? '进行中' : created.status }}
        </p>
        <div class="action-line">
          <el-button type="primary" @click="goTalent(created.job_id)">按此岗位找人</el-button>
          <el-button @click="resetForm">再发一个岗位</el-button>
        </div>
      </section>
    </div>
  </div>
</template>

<script setup>
// 职责：企业端岗位管理——JD 规则解析预览 + 创建岗位。
// 解析结果与门槛数值全部原样展示后端返回，前端不做任何换算或补齐。
import { ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'

import { createJob, parseJd } from '../api/enterprise'
import RouteHero from '../components/brand/RouteHero.vue'

const router = useRouter()

const title = ref('')
const jdText = ref('')
const parsing = ref(false)
const creating = ref(false)
const parseError = ref('')
const parsed = ref(null)
const created = ref(null)

async function onParse() {
  parsing.value = true
  parseError.value = ''
  try {
    const { data } = await parseJd(jdText.value)
    parsed.value = data.parsed_jd
  } catch (err) {
    parsed.value = null
    parseError.value = err?.response?.data?.detail || 'JD 解析失败，请稍后重试'
  } finally {
    parsing.value = false
  }
}

async function onCreate() {
  creating.value = true
  try {
    const { data } = await createJob({ title: title.value, jdText: jdText.value })
    created.value = data
    ElMessage.success('岗位已创建')
  } catch (err) {
    ElMessage.error(err?.response?.data?.detail || '岗位创建失败，请稍后重试')
  } finally {
    creating.value = false
  }
}

function resetForm() {
  created.value = null
  parsed.value = null
  parseError.value = ''
  title.value = ''
  jdText.value = ''
}

function goTalent(jobId) {
  router.push({ path: '/enterprise/talent', query: { job_id: String(jobId) } })
}
</script>

<style scoped>
.action-line {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  margin-top: 4px;
}

.hint-line {
  margin: 10px 0 0;
  color: var(--qh-text-mute, #8a93a3);
  font-size: 12px;
}

.spec-list {
  display: grid;
  grid-template-columns: auto 1fr;
  gap: 8px 16px;
  margin: 0 0 14px;
}

.spec-list dt {
  color: var(--qh-text-mute, #8a93a3);
  font-size: 13px;
}

.spec-list dd {
  margin: 0;
  font-size: 14px;
  font-weight: 600;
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

.warn-list {
  margin: 0;
  padding-left: 18px;
  font-size: 13px;
  color: #b7791f;
}

.empty-inline {
  font-size: 13px;
  color: var(--qh-text-mute, #8a93a3);
}

.empty-inline.is-error {
  color: #d83b32;
}

.created-card {
  border-color: rgba(76, 110, 245, 0.35);
}

.created-line {
  margin: 4px 0 12px;
  font-size: 13px;
  color: var(--qh-text-sub, #5b6472);
}
</style>
