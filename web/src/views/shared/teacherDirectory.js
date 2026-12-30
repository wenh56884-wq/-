// web/src/views/shared/teacherDirectory.js
// 职责：教师端 /teacher/classes 班级目录的统一拉取与「上次班级」恢复。
// 只读写页面筛选状态，不做权限判断；可见范围由后端按 JWT/租户隔离返回。

import http from '../../api/http'

/**
 * 拉取班级目录并填充页面筛选项 refs。
 * @param {object} deps 页面筛选项 ref
 * @param {boolean} deps.restoreRemembered 未选班级时是否优先恢复 qh_last_class
 * @returns {Promise<object>} 后端 data，供调用方读取 note 等字段
 */
export async function fetchTeacherClasses({
  classes, colleges, majors, className, college, major, restoreRemembered = false
}) {
  const { data } = await http.get('/teacher/classes')
  classes.value = data?.classes || []
  if (colleges) colleges.value = data?.colleges || []
  if (majors) majors.value = data?.majors || []
  if (!className.value) {
    if (restoreRemembered) {
      const remembered = localStorage.getItem('qh_last_class')
      const hit = classes.value.find((item) => item.class_name === remembered)
      className.value = hit ? hit.class_name : (classes.value[0]?.class_name || '')
      if (hit && college && major) {
        college.value = hit.college
        major.value = (hit.majors || [])[0] || ''
      }
    } else {
      className.value = classes.value[0]?.class_name || ''
    }
  }
  return data
}
