// web/src/api/enterprise.js
// 职责：企业端 B2B 页面唯一取数入口。身份由后端 JWT 注入，前端不传租户/企业编号，
// 也不在这里计算、补齐或修正任何数值；候选人学号/姓名/联系方式永不进前端，
// 只处理后端返回的 display_name 脱敏名与 candidate_key 不透明令牌。
import http from './http'

// JD 规则解析：返回 parsed_jd + warnings（纯规则引擎，不调模型）
export function parseJd(jdText) {
  return http.post('/enterprise/jobs/parse', { jd_text: jdText })
}

// 创建企业岗位：返回 job_id / status / parsed_jd
export function createJob({ title, jdText }) {
  return http.post('/enterprise/jobs', { title, jd_text: jdText })
}

// 岗位列表：分页与状态过滤由后端裁决，total 由后端 COUNT 返回
export function listJobs(params) {
  return http.get('/enterprise/jobs', { params })
}

// 按岗找人：job_id 与 jd_text 必须且只能提供一个（422 语义由后端裁决）
export function searchCandidates(payload) {
  return http.post('/enterprise/candidates/search', payload, { timeout: 60000 })
}

// 候选人详情：candidate_key 是不透明令牌，仅原样回显，不做任何加工
export function candidateDetail(candidateKey, params) {
  return http.get(
    `/enterprise/candidates/${encodeURIComponent(candidateKey)}`,
    { params },
  )
}

// 发起联系请求：409（岗位已关闭 / 重复提交）文案由后端返回，前端只展示不改写
export function contactCandidate(candidateKey, { jobId, message }) {
  return http.post(
    `/enterprise/candidates/${encodeURIComponent(candidateKey)}/contact`,
    { job_id: jobId, message },
  )
}

// 联系状态回查：只返回状态/时间/资源 ID，不含留言与任何 PII；无记录时 status=none
export function contactStatus(candidateKey, params) {
  return http.get(
    `/enterprise/candidates/${encodeURIComponent(candidateKey)}/contact-status`,
    { params },
  )
}
