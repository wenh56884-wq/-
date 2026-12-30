// web/src/views/shared/askAi.js
// 职责：让常驻的助手抽屉打开并自动发问。
// ShellLayout 不在本次改动范围内，这里仍走窗口事件，不改任何路由与布局。

/** 派发 qh:ask-ai 事件，助手抽屉收到后按 question 自动发问。 */
export function askAI(question) {
  window.dispatchEvent(new CustomEvent('qh:ask-ai', { detail: { question } }))
}
