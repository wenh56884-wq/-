// web/src/views/shared/url.js
// 职责：外链展示用的主机名提取（去掉 www. 前缀），解析失败一律返回空串。

export function hostOf(url) {
  try {
    return new URL(url).hostname.replace(/^www\./, '')
  } catch (err) {
    return ''
  }
}
