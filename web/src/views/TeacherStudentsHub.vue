<!-- 学生板块（教师端）：班级总览 → 学生档案 → 全班成绩，同一个对象的三层视角。
     原来三个入口在侧栏里并排，教师看完总览要去档案里找人、再跳成绩页，来回三次。 -->
<template>
  <div class="hub-page">
    <FreshmanGuide
      :open="teacherGuideOpen"
      role="teacher"
      @complete="finishTeacherGuide()"
      @skip="finishTeacherGuide()"
    />
    <HubBar v-model="tab" :tabs="tabs" aria-label="学生板块切换" data-tour="teacher-overview" @change="go" />

    <div v-show="tab === 'overview'" data-tour="teacher-warning"><TeacherDashboard /></div>
    <div v-show="tab === 'roster'"><TeacherStudents /></div>
    <div v-show="tab === 'grades'"><GradeReport /></div>
  </div>
</template>

<script setup>
import { onMounted, ref } from 'vue'

import FreshmanGuide, { guideStorageKey } from '../components/FreshmanGuide.vue'
import HubBar from '../components/hub/HubBar.vue'
import { useTabQuery } from '../composables/useTabQuery'
import GradeReport from './GradeReport.vue'
import TeacherDashboard from './TeacherDashboard.vue'
import TeacherStudents from './TeacherStudents.vue'

const tabs = [
  { key: 'overview', label: '班级总览', hint: '全班预警、绩点与意向分布' },
  { key: 'roster', label: '学生档案', hint: '点开单个学生看四维画像' },
  { key: 'grades', label: '全班成绩', hint: '按学期看课程成绩与班级排名' }
]

const { tab, go } = useTabQuery(tabs)

// 教师端首次进入自动开演；顶栏「新手指导」和 ?tour=1 由 ShellLayout 的全局实例负责。
const teacherGuideOpen = ref(false)

function maybeOpenTeacherGuide() {
  if (new URLSearchParams(window.location.search).get('tour') === '1') return
  try {
    if (localStorage.getItem(guideStorageKey('teacher')) === 'done') return
  } catch {
    /* 禁用本地存储时仍可看引导 */
  }
  teacherGuideOpen.value = true
}

function finishTeacherGuide() {
  teacherGuideOpen.value = false
  try {
    localStorage.setItem(guideStorageKey('teacher'), 'done')
  } catch {
    /* 同上 */
  }
}

onMounted(maybeOpenTeacherGuide)
</script>
