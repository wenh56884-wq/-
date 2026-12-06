<!-- 我的投递：学生自己录入的投递进展，数值全部来自后端 /applications/*。
     前端只做排序与呈现，不计算漏斗、不补 0；状态改动以 PATCH 成功回执为准，失败即回滚草稿。
     角色取不到时默认学生，教师端本轮不挂（班级聚合下一轮单独做）。 -->
<template>
  <div class="page bento-page apply-tracker" :class="{ 'is-ready': ready }" ref="rootRef">
    <div class="bento-grid">
      <!-- 页头 -->
      <section class="bento-card bento-span-4 apply-head qh-reveal">
        <div class="apply-head-copy">
          <p class="apply-eyebrow">MY APPLICATIONS · 我的投递</p>
          <h1>投出去的每一份，都有迹可循</h1>
          <p class="apply-lede">
            随手记一条，班级漏斗和你自己的进展就都有了。
            <span v-if="updatedText" class="apply-updated">更新于 {{ updatedText }}</span>
          </p>
        </div>
        <div class="apply-head-actions">
          <button type="button" class="apply-refresh" :disabled="loading" @click="load">刷新</button>
          <el-button v-if="isStudent" type="primary" :disabled="loading || !!error" @click="openDialog">
            + 录入投递
          </el-button>
        </div>
      </section>

      <!-- 教师端：本轮不挂学生个人录入，也不发个人数据请求 -->
      <section v-if="!isStudent" class="bento-card bento-span-4 state-panel qh-reveal">
        <p>「我的投递」是学生端功能，教师端班级聚合将在后续开放。</p>
      </section>

      <template v-else-if="isStudent">
        <!-- 接口失败：错误态，绝不用示例记录兜底 -->
        <section v-if="error" class="bento-card bento-span-4 state-panel is-error qh-reveal" role="alert">
          <h2>{{ error }}</h2>
          <p>本页不展示示例投递记录或历史快照，请稍后重试。</p>
          <button type="button" class="apply-retry" @click="load">重试</button>
        </section>

        <section v-else-if="loading" class="bento-card bento-span-4 state-panel qh-reveal" role="status">
          <span class="apply-loading-dot" aria-hidden="true" />
          正在读取投递记录…
        </section>

        <template v-else>
          <!-- 漏斗六格 + 合计：数字原样引用后端 funnel / total -->
          <section class="bento-card bento-span-4 funnel-card qh-reveal" aria-labelledby="funnel-title">
            <div class="funnel-top">
              <h2 id="funnel-title">投递漏斗</h2>
              <span class="funnel-total">合计 <b>{{ numberText(total) }}</b> 条</span>
            </div>
            <div class="funnel-grid">
              <div v-for="cell in FUNNEL_CELLS" :key="cell.key" class="funnel-cell">
                <span class="funnel-label">{{ cell.label }}</span>
                <span class="funnel-value">{{ numberText(funnel[cell.key]) }}</span>
              </div>
            </div>
            <p class="funnel-note">仅统计你自行录入的记录，不代表学校就业统计</p>
          </section>

          <!-- 空态：一句引导 + 主按钮 -->
          <section v-if="!rows.length" class="bento-card bento-span-4 empty-card qh-reveal">
            <span class="empty-glyph" aria-hidden="true">✎</span>
            <p class="empty-text">还没有投递记录。投完随手记一条，班级漏斗和你自己的进展就都有了</p>
            <el-button type="primary" @click="openDialog">+ 录入投递</el-button>
          </section>

          <!-- 列表：按投递日期倒序；窄屏由 el-table 自身横向滚动，页面不溢出 -->
          <section v-else class="bento-card bento-span-4 table-card qh-reveal">
            <div class="table-caption">
              <h2>投递明细</h2>
              <span>按投递日期倒序 · 状态可直接改</span>
            </div>
            <el-table :data="sortedRows" row-key="id" size="small" class="apply-table">
              <el-table-column prop="company" label="公司" min-width="120" show-overflow-tooltip />
              <el-table-column prop="title" label="岗位" min-width="130" show-overflow-tooltip />
              <el-table-column label="渠道" width="94">
                <template #default="{ row }">
                  <span class="ch-tag" :class="channelClass(row.channel)">{{ row.channel || '未标注' }}</span>
                </template>
              </el-table-column>
              <el-table-column prop="applied_on" label="投递日期" width="112" />
              <el-table-column label="状态" width="126">
                <template #default="{ row }">
                  <el-select
                    v-model="row.editStatus"
                    size="small"
                    class="status-select"
                    @change="onStatusChange(row)"
                  >
                    <el-option v-for="s in STATUSES" :key="s" :label="s" :value="s" />
                  </el-select>
                </template>
              </el-table-column>
              <el-table-column prop="note" label="备注" min-width="160" show-overflow-tooltip />
              <el-table-column label="操作" width="80" fixed="right">
                <template #default="{ row }">
                  <el-popconfirm
                    title="确认删除这条投递记录？"
                    confirm-button-text="删除"
                    cancel-button-text="取消"
                    width="200"
                    @confirm="onDelete(row)"
                  >
                    <template #reference>
                      <el-button link type="danger" size="small">删除</el-button>
                    </template>
                  </el-popconfirm>
                </template>
              </el-table-column>
            </el-table>
          </section>
        </template>
      </template>
    </div>

    <!-- 录入表单：校验失败不发请求，成功关闭并重新拉列表 -->
    <el-dialog
      v-model="dialogVisible"
      title="录入投递"
      width="560px"
      append-to-body
      class="apply-dialog"
      @open="resetForm"
    >
      <el-form ref="formRef" :model="form" :rules="rules" label-width="96px" @submit.prevent>
        <el-form-item label="公司名称" prop="company">
          <el-input v-model="form.company" placeholder="如 某某科技" maxlength="80" />
        </el-form-item>
        <el-form-item label="岗位名称" prop="title">
          <el-input v-model="form.title" placeholder="如 数据分析师" maxlength="80" />
        </el-form-item>
        <el-form-item label="渠道" prop="channel">
          <el-select v-model="form.channel" placeholder="选择渠道" class="dialog-field">
            <el-option v-for="c in CHANNELS" :key="c" :label="c" :value="c" />
          </el-select>
        </el-form-item>
        <el-form-item label="投递日期" prop="applied_on">
          <el-date-picker
            v-model="form.applied_on"
            type="date"
            value-format="YYYY-MM-DD"
            placeholder="选择日期"
            :editable="false"
            :disabled-date="isFutureDate"
            class="dialog-field"
          />
        </el-form-item>
        <el-form-item label="状态" prop="status">
          <el-select v-model="form.status" placeholder="选择状态" class="dialog-field">
            <el-option v-for="s in STATUSES" :key="s" :label="s" :value="s" />
          </el-select>
        </el-form-item>
        <el-form-item label="备注" prop="note">
          <el-input
            v-model="form.note"
            type="textarea"
            :rows="3"
            maxlength="500"
            show-word-limit
            placeholder="选填，如内推人、笔试时间等"
          />
        </el-form-item>
        <el-form-item label="岗位编号" prop="job_id">
          <el-input v-model="form.job_id" placeholder="选填，岗位库编号" maxlength="64" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="submitting" @click="submitForm">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { computed, nextTick, onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus/es/components/message/index.mjs'

import http, { currentRole } from '../../api/http'
import { useReveal } from '../../composables/useReveal'

const CHANNELS = Object.freeze(['校招', '网申', '内推', '宣讲会', '招聘会', '其他'])
const STATUSES = Object.freeze(['已投递', '已笔试', '已面试', '已录用', '已拒绝', '无回音'])
const FUNNEL_CELLS = Object.freeze([
  { key: 'applied', label: '已投递' },
  { key: 'written', label: '已笔试' },
  { key: 'interview', label: '已面试' },
  { key: 'offer', label: '已录用' },
  { key: 'rejected', label: '已拒绝' },
  { key: 'silent', label: '无回音' }
])
const CHANNEL_CLASS = Object.freeze({
  校招: 'ch-campus',
  网申: 'ch-online',
  内推: 'ch-refer',
  宣讲会: 'ch-talk',
  招聘会: 'ch-fair',
  其他: 'ch-other'
})

function channelClass(channel) {
  return CHANNEL_CLASS[channel] || 'ch-other'
}

// 只显示后端原值；缺字段显示破折号，不自己补 0、不算比例
function numberText(value) {
  return typeof value === 'number' && Number.isFinite(value) ? String(value) : '—'
}

function todayStr() {
  const d = new Date()
  const y = d.getFullYear()
  const m = String(d.getMonth() + 1).padStart(2, '0')
  const day = String(d.getDate()).padStart(2, '0')
  return `${y}-${m}-${day}`
}

function isFutureDate(date) {
  return date ? date.getTime() > new Date().setHours(23, 59, 59, 999) : false
}

// 身份只从登录态读；拿不到就默认学生，教师端本轮不请求个人数据
const role = currentRole() || 'student'
const isStudent = role !== 'teacher'

const rootRef = ref(null)
const { refresh: refreshReveal } = useReveal(rootRef)

const rows = ref([])
const total = ref(null)
const funnel = ref({})
const updatedAt = ref('')
const loading = ref(false)
const error = ref('')
const submitting = ref(false)
const dialogVisible = ref(false)
const formRef = ref(null)

const form = reactive({ company: '', title: '', channel: '校招', applied_on: '', status: '已投递', note: '', job_id: '' })

const rules = {
  company: [
    { required: true, message: '请填写公司名称', trigger: 'blur' },
    {
      validator: (_rule, value, callback) => {
        if (typeof value === 'string' && value.trim()) callback()
        else callback(new Error('公司名称不能只填空格'))
      },
      trigger: 'blur'
    }
  ],
  title: [
    { required: true, message: '请填写岗位名称', trigger: 'blur' },
    {
      validator: (_rule, value, callback) => {
        if (typeof value === 'string' && value.trim()) callback()
        else callback(new Error('岗位名称不能只填空格'))
      },
      trigger: 'blur'
    }
  ],
  applied_on: [
    { required: true, message: '请选择投递日期', trigger: 'change' },
    {
      validator: (_rule, value, callback) => {
        if (!value) callback(new Error('请选择投递日期'))
        else if (value > todayStr()) callback(new Error('投递日期不能晚于今天'))
        else callback()
      },
      trigger: 'change'
    }
  ],
  note: [
    {
      validator: (_rule, value, callback) => {
        if (typeof value === 'string' && value.length > 500) callback(new Error('备注最多 500 字'))
        else callback()
      },
      trigger: 'blur'
    }
  ]
}

const ready = computed(() => isStudent && !loading.value && !error.value)
const updatedText = computed(() => {
  if (!updatedAt.value) return ''
  return String(updatedAt.value).replace('T', ' ').slice(0, 16)
})

// 投递日期倒序；缺日期排最后，同日保持后端返回顺序（稳定排序）
const sortedRows = computed(() => [...rows.value].sort((a, b) => {
  const la = typeof a?.applied_on === 'string' ? a.applied_on : ''
  const lb = typeof b?.applied_on === 'string' ? b.applied_on : ''
  if (la === lb) return 0
  if (!la) return 1
  if (!lb) return -1
  return la > lb ? -1 : 1
}))

async function load() {
  if (!isStudent) return
  loading.value = true
  error.value = ''
  try {
    const { data: res } = await http.get('/applications/mine')
    const items = Array.isArray(res?.items) ? res.items : []
    rows.value = items.map((item) => ({ ...item, editStatus: item?.status }))
    total.value = res?.total
    funnel.value = res?.funnel && typeof res.funnel === 'object' ? res.funnel : {}
    updatedAt.value = typeof res?.updated_at === 'string' ? res.updated_at : ''
  } catch (err) {
    rows.value = []
    total.value = null
    funnel.value = {}
    updatedAt.value = ''
    error.value = `读取投递记录失败（${err?.response?.status || '网络异常'}）`
  } finally {
    loading.value = false
  }
  await nextTick()
  refreshReveal()
}

function resetForm() {
  form.company = ''
  form.title = ''
  form.channel = '校招'
  form.applied_on = todayStr()
  form.status = '已投递'
  form.note = ''
  form.job_id = ''
  formRef.value?.clearValidate()
}

function openDialog() {
  resetForm()
  dialogVisible.value = true
}

async function submitForm() {
  if (!formRef.value) return
  let valid = false
  try {
    valid = await formRef.value.validate()
  } catch {
    valid = false
  }
  if (!valid) return

  const payload = {
    company: form.company.trim(),
    title: form.title.trim(),
    channel: form.channel,
    applied_on: form.applied_on,
    status: form.status,
    note: form.note
  }
  if (form.job_id.trim()) payload.job_id = form.job_id.trim()

  submitting.value = true
  try {
    await http.post('/applications', payload)
    dialogVisible.value = false
    ElMessage.success('已录入投递记录')
    await load()
  } catch {
    // 失败原因由 http 拦截器统一提示，列表保持原样
  } finally {
    submitting.value = false
  }
}

// 状态改动：v-model 绑定的是草稿 editStatus，权威值只在 PATCH 成功后写入 row.status。
// 失败把草稿改回原值，select 立刻回显，不留在假状态。
async function onStatusChange(row) {
  const target = row.editStatus
  const original = row.status
  if (target === original) return
  try {
    const { data: res } = await http.patch(`/applications/${encodeURIComponent(row.id)}`, { status: target })
    row.status = res?.status ?? target
    row.editStatus = row.status
    ElMessage({ message: '状态已更新', type: 'success', duration: 1600 })
  } catch {
    row.editStatus = original
  }
}

async function onDelete(row) {
  try {
    await http.delete(`/applications/${encodeURIComponent(row.id)}`)
    ElMessage.success('已删除投递记录')
    await load()
  } catch {
    // 失败原因由 http 拦截器统一提示，不本地删行
  }
}

onMounted(load)
</script>

<style scoped>
.apply-tracker {
  min-width: 0;
  color: var(--bento-text);
}

.apply-head {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-end;
  justify-content: space-between;
  gap: 16px;
}

.apply-head-copy { min-width: 0; }
.apply-eyebrow {
  margin: 0 0 6px;
  color: var(--bento-accent);
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.12em;
}
.apply-lede { margin: 0; color: var(--bento-sub); font-size: 13px; }
.apply-updated { margin-left: 8px; color: var(--bento-mute); font-size: 12px; }
.apply-head h1 { margin: 0 0 4px; font-size: clamp(18px, 1.8vw, 23px); line-height: 1.35; }

.apply-head-actions {
  display: flex;
  flex: none;
  align-items: center;
  gap: 10px;
}
.apply-refresh, .apply-retry {
  padding: 7px 14px;
  border: 1px solid var(--bento-border-strong);
  border-radius: 10px;
  background: #fff;
  color: var(--bento-sub);
  font: inherit;
  font-size: 13px;
  cursor: pointer;
  transition: border-color 220ms ease, color 220ms ease;
}
.apply-refresh:hover, .apply-retry:hover { border-color: var(--bento-accent); color: var(--bento-accent); }
.apply-refresh:disabled { opacity: 0.55; cursor: default; }

.state-panel {
  min-height: 200px;
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  justify-content: center;
  gap: 10px;
  color: var(--bento-sub);
  font-size: 13px;
}
.state-panel.is-error { border-color: rgba(216, 59, 50, 0.4); }
.state-panel h2 { margin: 0; color: var(--cf-danger, #d83b32); font-size: 17px; }
.state-panel p { margin: 0; }
.apply-loading-dot {
  width: 10px;
  height: 10px;
  border: 2px solid var(--bento-accent);
  border-right-color: transparent;
  border-radius: 50%;
  animation: apply-spin 800ms linear infinite;
}
@keyframes apply-spin { to { transform: rotate(360deg); } }

/* ---------- 漏斗 ---------- */
.funnel-top {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 16px;
}
.funnel-top h2 { margin: 0; font-size: 15px; }
.funnel-total { color: var(--bento-sub); font-size: 12px; }
.funnel-total b {
  color: var(--bento-accent);
  font-size: 15px;
  font-variant-numeric: tabular-nums;
}
.funnel-grid {
  display: grid;
  grid-template-columns: repeat(6, minmax(0, 1fr));
  gap: 12px;
}
.funnel-cell {
  min-width: 0;
  padding: 14px 12px;
  border: 1px solid var(--bento-border);
  border-radius: 12px;
  background: #f8faff;
  transition: transform 260ms var(--bento-ease), border-color 260ms var(--bento-ease),
    box-shadow 260ms var(--bento-ease);
}
.funnel-cell:hover {
  transform: translateY(-3px);
  border-color: rgba(25, 81, 195, 0.32);
  box-shadow: 0 10px 24px rgba(23, 43, 90, 0.09);
}
.funnel-label { display: block; color: var(--bento-sub); font-size: 12px; }
/* 渐变字沿用 InnovationHub .kpi-value：靛蓝渐变 + tabular-nums，不用 --tech-gradient */
.funnel-value {
  display: block;
  margin-top: 8px;
  font-size: 30px;
  font-weight: 700;
  line-height: 1.15;
  letter-spacing: -0.03em;
  font-variant-numeric: tabular-nums;
  background: linear-gradient(120deg, #123a8f, #1951c3 55%, #3f70d4);
  -webkit-background-clip: text;
  background-clip: text;
  color: transparent;
}
.funnel-note {
  margin: 14px 0 0;
  padding-top: 12px;
  border-top: 1px dashed var(--bento-border);
  color: var(--bento-mute);
  font-size: 12px;
}

/* ---------- 空态 ---------- */
.empty-card {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 12px;
  padding: 36px 20px;
  text-align: center;
}
.empty-glyph {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 52px;
  height: 52px;
  border-radius: 14px;
  background: var(--bento-accent-soft);
  color: var(--bento-accent);
  font-size: 24px;
}
.empty-text { max-width: 520px; margin: 0 0 4px; color: var(--bento-sub); font-size: 14px; line-height: 1.7; }

/* ---------- 表格 ---------- */
.table-card { min-width: 0; }
.table-caption {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 14px;
}
.table-caption h2 { margin: 0; font-size: 15px; }
.table-caption span { color: var(--bento-mute); font-size: 12px; }
.apply-table { width: 100%; }
.status-select { width: 100%; }

.ch-tag {
  display: inline-flex;
  align-items: center;
  padding: 2px 8px;
  border: 1px solid transparent;
  border-radius: 999px;
  font-size: 12px;
  line-height: 1.5;
  white-space: nowrap;
}
/* 六渠道各一色：低饱和底色 + 加深文字，白底上对比度足够 */
.ch-campus { background: #eaf0fc; border-color: #d2ddf4; color: #35549b; }
.ch-online  { background: #e7f3f1; border-color: #c9e2dd; color: #2c756a; }
.ch-refer   { background: #f4edf8; border-color: #e4d2ee; color: #714b89; }
.ch-talk    { background: #fbf2e4; border-color: #f0dfc2; color: #8d6428; }
.ch-fair    { background: #fbece8; border-color: #f2d4cc; color: #9a4d3d; }
.ch-other   { background: #eef0f3; border-color: #dcdfe5; color: #59616e; }

/* ---------- 弹窗 ---------- */
.apply-dialog { max-width: calc(100vw - 32px); }
.dialog-field { width: 100%; }

/* ---------- 响应式：1440 一行 / 1024 两行 / 390 两列 ---------- */
@media (max-width: 1180px) {
  .funnel-grid { grid-template-columns: repeat(3, minmax(0, 1fr)); }
}
@media (max-width: 520px) {
  .funnel-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; }
  .funnel-value { font-size: 26px; }
  .apply-head-actions { width: 100%; }
  .apply-dialog :deep(.el-form-item) { margin-bottom: 14px; }
}

@media (prefers-reduced-motion: reduce) {
  .apply-tracker *,
  .apply-tracker *::before,
  .apply-tracker *::after {
    animation: none !important;
    transition: none !important;
  }
  .funnel-cell:hover { transform: none; }
  .apply-tracker .qh-reveal { opacity: 1; transform: none; }
}
</style>
