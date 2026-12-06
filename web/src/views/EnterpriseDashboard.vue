<template>
  <div class="page bento-page">
    <div class="bento-grid">
      <!-- 航线页头：三个总数都由后端 COUNT 返回，前端不做任何统计 -->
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
          <el-button @click="goJobs">发布岗位</el-button>
        </template>
      </RouteHero>

      <!-- 接口未就绪：只显示错误与重试，不渲染任何数字 -->
      <section v-if="error" class="bento-card bento-span-4 state-panel is-error" role="alert">
        <h2>{{ error }}</h2>
        <p>本页不使用示例数字代替真实结果，请稍后重试。</p>
        <el-button type="primary" :loading="loading" @click="loadAll">重试</el-button>
      </section>
      <section v-else-if="loading" class="bento-card bento-span-4 state-panel" role="status">
        <span class="loading-dot" aria-hidden="true" />
        正在读取企业岗位数据…
      </section>

      <template v-else>
        <section class="bento-card bento-span-4 filter-bar qh-reveal" :style="{ '--qh-index': 1 }">
          <el-form inline @submit.prevent>
            <el-form-item label="岗位状态">
              <el-select v-model="status" clearable placeholder="全部状态" style="width: 150px" @change="reload">
                <el-option label="进行中" value="open" />
                <el-option label="已关闭" value="closed" />
              </el-select>
            </el-form-item>
            <el-form-item>
              <el-button :loading="listLoading" @click="reload">刷新</el-button>
            </el-form-item>
          </el-form>
          <div class="engine-line">
            <span>分页 total 与各状态数量均由后端 COUNT 返回，前端不做统计。</span>
          </div>
        </section>

        <section class="bento-card bento-span-4 qh-reveal" :style="{ '--qh-index': 2 }">
          <el-table v-loading="listLoading" :data="jobs">
            <el-table-column prop="title" label="岗位名称" min-width="180" show-overflow-tooltip />
            <el-table-column label="状态" width="96">
              <template #default="{ row }">
                <el-tag :type="row.status === 'open' ? 'success' : 'info'" size="small">
                  {{ row.status === 'open' ? '进行中' : row.status === 'closed' ? '已关闭' : row.status }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column label="方向" min-width="130">
              <template #default="{ row }">{{ row.parsed_jd?.direction || '—' }}</template>
            </el-table-column>
            <el-table-column label="技能要求" min-width="220">
              <template #default="{ row }">
                <span v-if="row.parsed_jd?.skill_tags?.length" class="tag-line">
                  <el-tag v-for="t in row.parsed_jd.skill_tags.slice(0, 5)" :key="t" size="small" class="skill-tag">{{ t }}</el-tag>
                </span>
                <span v-else>—</span>
              </template>
            </el-table-column>
            <el-table-column label="创建时间" width="180">
              <template #default="{ row }">{{ row.created_at || '—' }}</template>
            </el-table-column>
            <el-table-column label="操作" width="150" fixed="right">
              <template #default="{ row }">
                <el-button size="small" type="primary" plain @click="goTalent(row.job_id)">按此岗位找人</el-button>
              </template>
            </el-table-column>
            <template #empty>该企业还没有岗位，去「岗位管理」发布第一个岗位。</template>
          </el-table>
          <div class="pager-line">
            <el-pagination
              layout="total, prev, pager, next"
              :total="total"
              :current-page="page"
              :page-size="pageSize"
              @current-change="onPage"
            />
          </div>
        </section>
      </template>
    </div>
  </div>
</template>

<script setup>
// 职责：企业端工作台——岗位总览 + 各状态数量（全部由后端返回）+ 按岗找人入口。
// 身份由后端 JWT 注入，前端不传企业编号；这里不计算、不补齐任何数值。
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'

import { listJobs } from '../api/enterprise'
import RouteHero from '../components/brand/RouteHero.vue'

const router = useRouter()

const loading = ref(true)
const error = ref('')
const listLoading = ref(false)
const jobs = ref([])
const total = ref(0) // 后端 COUNT，前端不自算
const page = ref(1)
const pageSize = ref(20)
const status = ref('')
// 三个总数分别来自三次后端 COUNT；未加载完成前显示占位，不用 0 冒充
const countAll = ref(null)
const countOpen = ref(null)
const countClosed = ref(null)

const heroStats = computed(() => [
  { label: '全部岗位', value: countAll.value === null ? '—' : countAll.value },
  { label: '进行中', value: countOpen.value === null ? '—' : countOpen.value, tone: 'good' },
  { label: '已关闭', value: countClosed.value === null ? '—' : countClosed.value, tone: 'unknown' },
])

async function loadList() {
  listLoading.value = true
  try {
    const params = { page: page.value, page_size: pageSize.value }
    if (status.value) params.status = status.value
    const { data } = await listJobs(params)
    jobs.value = data.items || []
    total.value = data.total || 0
    error.value = ''
  } catch (err) {
    error.value = err?.response?.data?.detail || '岗位列表读取失败'
  } finally {
    listLoading.value = false
  }
}

async function loadCounts() {
  const [all, open, closed] = await Promise.all([
    listJobs({ page: 1, page_size: 1 }),
    listJobs({ status: 'open', page: 1, page_size: 1 }),
    listJobs({ status: 'closed', page: 1, page_size: 1 }),
  ])
  countAll.value = all.data.total
  countOpen.value = open.data.total
  countClosed.value = closed.data.total
}

async function loadAll() {
  loading.value = true
  try {
    await loadCounts()
    await loadList()
  } catch (err) {
    error.value = err?.response?.data?.detail || '企业工作台读取失败'
  } finally {
    loading.value = false
  }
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
  color: #d83b32;
  font-size: 17px;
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

.engine-line {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  color: var(--qh-text-mute, #8a93a3);
  font-size: 12px;
}

.tag-line {
  display: inline-flex;
  flex-wrap: wrap;
  gap: 4px;
}

.skill-tag {
  font-weight: 400;
}

.pager-line {
  display: flex;
  justify-content: flex-end;
  margin-top: 14px;
}
</style>
