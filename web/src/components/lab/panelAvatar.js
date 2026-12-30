// web/src/components/lab/panelAvatar.js
// 职责：圆桌评审与复盘卡共用的面试官头像渐变（tech / hr / pressure 三档）。
// 边界：只给背景色，不参与任何评分口径；未识别角色退回中性灰。

const AVATAR_GRADIENT = {
  tech: 'linear-gradient(135deg, #1d4ed8 0%, #38bdf8 100%)',
  hr: 'linear-gradient(135deg, #0f766e 0%, #2dd4bf 100%)',
  pressure: 'linear-gradient(135deg, #b91c1c 0%, #fb923c 100%)'
}

export function avatarStyle(p) {
  return { background: AVATAR_GRADIENT[p?.id] || 'linear-gradient(135deg, #334155 0%, #64748b 100%)' }
}
