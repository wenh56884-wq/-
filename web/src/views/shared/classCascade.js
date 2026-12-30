// web/src/views/shared/classCascade.js
// 职责：教师端「学院 → 专业 → 班级」三级级联的公共状态处理。
// 只做筛选与联动，不改任何后端数据；班级目录仍由各页自己从 /teacher/classes 拉取。

import { computed } from 'vue'

const HISTORY_KEY = 'qh_class_history'

/**
 * 记住最近选过的班级：去重后最多留 10 个，并同步 qh_last_class。
 * @param {string} name 班级名；空值直接忽略
 */
export function rememberClass(name) {
  if (!name) return
  const history = JSON.parse(localStorage.getItem(HISTORY_KEY) || '[]')
  const next = [name, ...history.filter((item) => item !== name)].slice(0, 10)
  localStorage.setItem(HISTORY_KEY, JSON.stringify(next))
  localStorage.setItem('qh_last_class', name)
}

/** 班级选项里的专业标注：单专业直接显示，多专业显示数量 */
export function majorLabel(item) {
  const list = item?.majors || []
  if (!list.length) return '专业未填'
  return list.length === 1 ? list[0] : `${list.length} 个专业`
}

/**
 * 装配三级级联：返回筛选项与三个联动处理函数。
 * @param {object} deps 页面自己的 ref：classes / majors / college / major / className
 * @param {Function} deps.loadClass 班级变化后要重跑的加载函数（无参调用）
 */
export function useClassCascade({ classes, majors, college, major, className, loadClass }) {
  // 三级级联：学院 → 专业 → 班级
  const majorOptions = computed(() =>
    college.value ? majors.value.filter((item) => item.college === college.value) : []
  )

  const filteredClasses = computed(() => {
    let list = classes.value
    if (college.value) list = list.filter((item) => item.college === college.value)
    // 一个班可能挂多个专业，只要包含所选专业就算命中
    if (major.value) list = list.filter((item) => (item.majors || []).includes(major.value))
    return list
  })

  // 换学院：专业清空，班级落到该学院第一个班
  function onCollegeChange(value) {
    major.value = ''
    const list = value ? filteredClasses.value : classes.value
    if (!list.some((item) => item.class_name === className.value)) {
      className.value = list[0]?.class_name || ''
      rememberClass(className.value)
      loadClass()
    }
  }

  // 换专业：班级落到该专业第一个班
  function onMajorChange() {
    const list = filteredClasses.value
    if (!list.some((item) => item.class_name === className.value)) {
      className.value = list[0]?.class_name || ''
      rememberClass(className.value)
      loadClass()
    }
  }

  function onClassChange() {
    // 直接选班级时把上级两项补齐，保证三级筛选状态与当前班级一致
    const meta = classes.value.find((item) => item.class_name === className.value)
    if (meta) {
      if (!college.value) college.value = meta.college || ''
      if (!major.value) major.value = (meta.majors || [])[0] || ''
    }
    rememberClass(className.value)
    loadClass()
  }

  return { majorOptions, filteredClasses, onCollegeChange, onMajorChange, onClassChange }
}
