// web/src/views/shared/pageReveal.js
// 职责：页面入场编排的公共装配——根节点 ref + useReveal + 「下一拍再扫一遍」的 queueReveal。
// 只做时机编排，不改任何元素的样式与结构。

import { nextTick, ref } from 'vue'
import { useReveal } from '../../composables/useReveal'

/** 返回 { pageRoot, queueReveal }：模板绑 ref="pageRoot"，数据刷新后调 queueReveal()。 */
export function usePageReveal() {
  const pageRoot = ref(null)
  const { refresh } = useReveal(pageRoot)

  function queueReveal() {
    nextTick(refresh)
  }

  return { pageRoot, queueReveal }
}
