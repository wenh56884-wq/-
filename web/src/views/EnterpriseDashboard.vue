<template>
  <div class="page bento-page">
    <div class="bento-grid">
      <!-- 企业工作台 Hero：所有总数严格由后端 COUNT 返回 -->
      <RouteHero
        class="bento-span-4 hero-slot qh-reveal qh-hero"
        :style="{ '--qh-index': 0 }"
        tone="teacher"
        eyebrow="校企协同 · 企业工作台"
        title="授权池里的每一位候选人，都是学校明确授权可见的"
        desc="岗位发布与按岗找人共用同一套确定性引擎；候选人学号与联系方式永不展示，联系请求由学校或学生处理。"
        :stats="heroStats"
      >
        <template #actions>
          <el-button type="primary" @click="goTalent()">按岗找人</el-button>
          <el-button @click="goJobs">发布新岗位</el-button>
        </template>
      </RouteHero>

      <StatePanel
        v-if="error"
        class="bento-span-4"
        :variant="errorStatus === 403 ? 'forbidden' : errorStatus === 409 ? 'conflict' : 'error'"
        :code="errorStatus ? `HTTP ${errorStatus}` : ''"
        :title="error"
        desc="本页不使用示例数字代替真实结果，请确认服务连接或权限后重试。"
        retryable
        :retrying="loading"
        @retry="loadAll"
      />

      <StatePanel
        v-else-if="loading"
        class="bento-span-4"
        variant="loading"
        title="正在同步企业岗位与状态统计…"
      />

      <template v-else>
        <!-- 状态筛选分段条 -->
        <section class="bento-card bento-span-4 toolbar-card qh-reveal" :style="{ '--qh-index': 1 }">
          <div class="toolbar-row">
            <div class="status-pills" role="tablist" aria-label="按岗位状态筛选">
              <button
                type="button"
                class="status-pill"
                :class="{ 'is-active': status === '' }"
                @click="pickStatus('')"
              >
                <span>全部岗位</span>
                <b>{{ countAll ?? '—' }}</b>
              </button>
              <button
                type="button"
                class="status-pill is-open"
                :class="{ 'is-active': status === 'open' }"
                @click="pickStatus('open')"
              >
                <i class="pill-dot" />
                <span>进行中</span>
                <b>{{ countOpen ?? '—' }}</b>
              </button>
              <button
                type="button"
                class="status-pill is-closed"
                :class="{ 'is-active': status === 'closed' }"
                @click="pickStatus('closed')"
              >
                <i class="pill-dot" />
                <span>已关闭</span>
                <b>{{ countClosed ?? '—' }}</b>
              </button>
            </div>

            <div class="toolbar-actions">
              <span class="engine-note">分页 total 与状态数量均由后端 COUNT 返回</span>
              <el-button size="small" :loading="listLoading" @click="reload">刷新列表</el-button>
            </div>
          </div>
        </section>

        <!-- 岗位目录表 -->
        <section class="bento-card bento-span-4 qh-reveal" :style="{ '--qh-index': 2 }">
          <StatePanel
            v-if="!listLoading && !jobs.length"
            variant="empty"
            compact
            title="当前筛选条件下暂无岗位"
            desc="前往「岗位管理」粘贴 JD，规则引擎将自动提取方向、门槛与技能标签。"
          >
            <template #actions>
              <el-button type="primary" @click="goJobs">去发布第一个岗位</el-button>
            </template>
          </StatePanel>

          <template v-else>
            <el-table v-loading="listLoading" :data="jobs" stripe>
              <el-table-column prop="title" label="岗位名称" min-width="200" show-overflow-tooltip>
                <template #default="{ row }">
                  <span class="job-name-cell">{{ row.title || '—' }}</span>
                </template>
              </el-table-column>
              <el-table-column label="状态" width="104">
                <template #default="{ row }">
                  <el-tag :type="row.status === 'open' ? 'success' : 'info'" size="small" effect="light">
                    {{ row.status === 'open' ? '进行中' : row.status === 'closed' ? '已关闭' : row.status || '—' }}
                  </el-tag>
                </template>
              </el-table-column>
              <el-table-column label="方向" min-width="130">
                <template #default="{ row }">
                  <span v-if="row.parsed_jd?.direction" class="dir-chip">{{ row.parsed_jd.direction }}</span>
                  <span v-else class="muted">—</span>
                </template>
              </el-table-column>
              <el-table-column label="技能要求" min-width="240">
                <template #default="{ row }">
                  <span v-if="row.parsed_jd?.skill_tags?.length" class="tag-line">
                    <el-tag v-for="t in row.parsed_jd.skill_tags.slice(0, 5)" :key="t" size="small" effect="plain" class="skill-tag">{{ t }}</el-tag>
                  </span>
                  <span v-else class="muted">—</span>
                </template>
              </el-table-column>
              <el-table-column label="创建时间" width="175">
                <template #default="{ row }">
                  <span class="mono-cell">{{ row.created_at || '—' }}</span>
                </template>
              </el-table-column>
              <el-table-column label="操作" width="150" fixed="right">
                <template #default="{ row }">
                  <el-button
                    size="small"
                    type="primary"
                    plain
                    :disabled="row.status === 'closed'"
                    @click="goTalent(row.job_id)"
                  >
                    按此岗位找人
                  </el-button>
                </template>
              </el-table-column>
            </el-table>

            <div class="pager-line">
              <el-pagination
                v-if="total !== null && total !== undefined"
                layout="total, prev, pager, next"
                :total="total"
                :current-page="page"
                :page-size="pageSize"
                @current-change="onPage"
              />
              <span v-else class="muted">共 — 条</span>
            </div>
          </template>
        </section>
      </template>
    </div>
  </div>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'

import { listJobs } from '../api/enterprise'
import { errorMessage } from '../api/http'
import RouteHero from '../components/brand/RouteHero.vue'
import StatePanel from '../components/common/StatePanel.vue'

const router = useRouter()

const loading = ref(true)
const error = ref('')
const errorStatus = ref(0)
const listLoading = ref(false)
const jobs = ref([])
const total = ref(null)
const page = ref(1)
const pageSize = ref(20)
const status = ref('')
const countAll = ref(null)
const countOpen = ref(null)
const countClosed = ref(null)

const heroStats = computed(() => [
  { label: '全部岗位', value: countAll.value ?? '—' },
  { label: '进行中', value: countOpen.value ?? '—', tone: 'good' },
  { label: '已关闭', value: countClosed.value ?? '—', tone: 'unknown' }
])

async function loadList() {
  listLoading.value = true
  try {
    const params = { page: page.value, page_size: pageSize.value }
    if (status.value) params.status = status.value
    const { data } = await listJobs(params)
    jobs.value = data.items || []
    total.value = data.total ?? null
    error.value = ''
    errorStatus.value = 0
  } catch (err) {
    errorStatus.value = err?.response?.status || 0
    error.value = errorMessage(err, '岗位列表读取失败')
  } finally {
    listLoading.value = false
  }
}

async function loadCounts() {
  const [all, open, closed] = await Promise.all([
    listJobs({ page: 1, page_size: 1 }),
    listJobs({ status: 'open', page: 1, page_size: 1 }),
    listJobs({ status: 'closed', page: 1, page_size: 1 })
  ])
  countAll.value = all.data.total ?? null
  countOpen.value = open.data.total ?? null
  countClosed.value = closed.data.total ?? null
}

async function loadAll() {
  loading.value = true
  error.value = ''
  errorStatus.value = 0
  try {
    await loadCounts()
    await loadList()
  } catch (err) {
    errorStatus.value = err?.response?.status || 0
    error.value = errorMessage(err, '企业工作台读取失败')
  } finally {
    loading.value = false
  }
}

function pickStatus(next) {
  if (status.value === next) return
  status.value = next
  reload()
}

function reload() {
  page.value = 1
  loadList()
}

function onPage(next) {
  page.value = next
  loadList()
}

function goTalent(jobId) {
  router.push(jobId ? { path: '/enterprise/talent', query: { job_id: String(jobId) } } : '/enterprise/talent')
}

function goJobs() {
  router.push('/enterprise/jobs')
}

onMounted(loadAll)
</script>

<style scoped>
.toolbar-card {
  padding: 14px 20px;
}

.toolbar-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 14px;
  flex-wrap: wrap;
}

.status-pills {
  display: inline-flex;
  gap: 8px;
  flex-wrap: wrap;
}

.status-pill {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  padding: 7px 14px;
  border: 1px solid var(--qh-border);
  border-radius: 999px;
  background: #f8fafd;
  color: var(--qh-text-sub);
  font-family: inherit;
  font-size: 13px;
  font-weight: 550;
  cursor: pointer;
  transition: border-color 150ms ease, background-color 150ms ease, color 150ms ease;
}

.status-pill b {
  font-family: var(--cf-font-mono);
  font-size: 12.5px;
  padding: 1px 7px;
  border-radius: 999px;
  background: #e2e8f0;
  color: var(--qh-text);
}

.status-pill.is-active {
  border-color: var(--qh-primary);
  background: #eaf0ff;
  color: var(--qh-primary-deep);
}

.status-pill.is-active b {
  background: var(--qh-primary);
  color: #ffffff;
}

.pill-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: #94a3b8;
}

.status-pill.is-open .pill-dot { background: var(--qh-teal); }

.toolbar-actions {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}

.engine-note {
  font-size: 12px;
  color: var(--qh-text-mute);
}

.job-name-cell {
  font-weight: 650;
  color: var(--qh-text);
}

.dir-chip {
  padding: 2px 9px;
  border-radius: 999px;
  background: #f1f5f9;
  color: var(--qh-text-sub);
  font-size: 12px;
  font-weight: 550;
}

.tag-line {
  display: inline-flex;
  flex-wrap: wrap;
  gap: 5px;
}

.skill-tag {
  font-weight: 500;
}

.mono-cell {
  font-family: var(--cf-font-mono);
  font-size: 12.5px;
  color: var(--qh-text-sub);
}

.pager-line {
  display: flex;
  justify-content: flex-end;
  margin-top: 16px;
}
</style>
