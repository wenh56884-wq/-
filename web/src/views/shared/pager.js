// web/src/views/shared/pager.js
// 职责：列表页共用的分页状态处理——回到第一页重查 / 翻到指定页重查。
// 只管页码与触发时机，请求参数仍由各页自己的 loadList 组装。

import { ref } from 'vue'

/**
 * 装配分页：返回 page（响应式页码）、reload、onPage。
 * @param {Function} loadList 拉取当前页数据的函数（无参调用）
 */
export function usePager(loadList) {
  const page = ref(1)

  function reload() {
    page.value = 1
    loadList()
  }

  function onPage(next) {
    page.value = next
    loadList()
  }

  return { page, reload, onPage }
}
