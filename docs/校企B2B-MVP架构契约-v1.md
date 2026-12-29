# 启航·校企 B2B MVP 架构契约 v1

> 日期：2026-12-06  
> 适用根目录：`D:/qihang`  
> 主线：企业发岗 → 按岗找人 → 查看可信理由 → 发起联系  
> 本文件是后端、前端、数据并行施工的唯一接口依据；未写入本文件的字段不得自行扩张。

## 1. 结论与不可妥协边界

1. **一套系统、三种角色**：`enterprise`（企业）、`teacher`（学校）、`student`（学生）共用 FastAPI 与 Vue 骨架，按角色分路由；不另建三套服务。
2. **数值只出自引擎**：分数、排名、维度分、候选人数、比例只能由 `engine/` 计算。Vue、路由层和 DeepSeek 都不得计算、补写或改写这些值。
3. **身份只出自 JWT**：`enterprise_id / teacher_id / student_id / tenant_id` 均由后端从登录态解析。请求体、URL、对话文本不得传入这些身份字段。
4. **资源标识不等于登录身份**：`job_id` 是岗位资源 ID，`candidate_key` 是不可反推学号的候选人资源令牌，二者可用于选择资源；后端仍须做租户与授权校验。
5. **企业候选人池来自授权关系**：禁止用企业 `tenant_id` 直接查询 `学生.租户编号`。企业租户和学校租户是不同主体，必须通过 `候选人授权` 连接。
6. **查无即空**：无授权、授权过期、无匹配结果都返回 `items=[]` 和 `note`，不得用模型记忆或前端假数据补齐。
7. **联系不等于泄露联系方式**：企业只能创建联系请求；手机号、邮箱、完整姓名、学号不在企业 API 返回。

### 当前代码必须停止沿用的临时口径

- `app/routers/enterprise.py` 当前以 `require_teacher` 承载企业访问，只能视为学校侧原型，不能作为企业端验收。
- 当前 `_student_nos(ctx.tenant_id)` 是本校学生扫描，不是企业授权候选人池。
- 当前路由里的 `candidate_pool=len(students)` 违反“人数由 engine 计算”，删除该字段，以引擎的 `candidate_cnt` 为唯一候选人数。
- 当前返回 `student_no` 不符合企业侧最小可见范围，外部只返回 `candidate_key` 与脱敏展示名。

## 2. 角色与请求上下文

| 角色 | `actor_type` | JWT 必须含 | 数据范围 |
|---|---|---|---|
| 企业 | `enterprise` | `tenant_id`、`enterprise_id` | 本企业岗位；本企业已授权候选人 |
| 学校 | `teacher` | `tenant_id`、`teacher_id` | 本校学生，仍受任教范围约束 |
| 学生 | `student` | `tenant_id`、`student_id` | 本人数据与本人授权状态 |

后端改动边界：

- `ToolContext` 增加 `enterprise_id: int | None = None`。
- `app.auth` 增加 `ROLE_ENTERPRISE="enterprise"`、`require_enterprise`。
- `require_enterprise` 必须同时检查角色和非空 `enterprise_id`，失败返回 403。
- 现有教学工具的 `_ACTORS` 仍为 `teacher/student`，不得因为新增企业角色而让企业进入既有教学工具。
- 所有企业请求模型使用 Pydantic `extra="forbid"`；出现 `tenant_id / enterprise_id / teacher_id / student_id / student_no` 一律 422。

## 3. 端到端调用链

```mermaid
flowchart LR
  A[企业登录] --> B[FastAPI 解析 JWT]
  B --> C[创建岗位并保存 JD]
  C --> D[engine 规则解析 JD]
  D --> E[按企业租户查询有效候选人授权]
  E --> F[按授权中的学校租户读取学生画像]
  F --> G[engine.score_job 计算分数与理由]
  G --> H[engine.candidate_search 稳定排序]
  H --> I[API 返回脱敏候选人及数字出处]
  I --> J[企业发起联系请求]
  J --> K[学校或学生后续处理]
```

关键顺序不能调换：**先授权过滤，再读取画像，再评分**。不得先读全校学生再于内存里筛选授权。

## 4. API 总表

所有业务接口都要求 `Authorization: Bearer <token>`；时间字段统一 ISO 8601 字符串。

| 接口 | 方法 | 作用 | 鉴权 | 数据层过滤 |
|---|---|---|---|---|
| `/auth/login` | POST | 三角色登录 | 公开 | 账号所属租户由库记录确定 |
| `/enterprise/jobs/parse` | POST | JD 规则解析，不落库 | `require_enterprise` | 不查学生 |
| `/enterprise/jobs` | POST | 创建并发布企业岗位 | `require_enterprise` | 企业、租户均取 JWT |
| `/enterprise/jobs` | GET | 本企业岗位列表 | `require_enterprise` | `企业岗位.租户编号=ctx.tenant_id` |
| `/enterprise/candidates/search` | POST | 按 JD 或已发岗位检索人才 | `require_enterprise` | `候选人授权.企业租户编号=ctx.tenant_id` |
| `/enterprise/candidates/{candidate_key}` | GET | 候选人详情及数字出处 | `require_enterprise` | 候选人键 + 企业租户 + 有效授权 |
| `/enterprise/candidates/{candidate_key}/contact` | POST | 创建联系请求 | `require_enterprise` | 候选人、岗位均校验本企业租户 |
| `/enterprise/candidates/{candidate_key}/contact` | GET | 按候选人回查联系状态（别名 `/contact-status`） | `require_enterprise` | 候选人键 + 企业租户 + 有效授权 |
| `/enterprise/contacts/{request_id}` | GET | 按联系请求 ID 回查状态 | `require_enterprise` | `候选人联系记录.企业租户编号=ctx.tenant_id` |
| `/enterprise/contacts` | GET | 本企业联系记录列表（仅状态字段） | `require_enterprise` | `候选人联系记录.企业租户编号=ctx.tenant_id` |

统一错误：

| 状态 | 含义 |
|---|---|
| 401 | 未登录、token 无效或过期 |
| 403 | 角色不符、企业身份缺失 |
| 404 | 资源不存在或不属于当前企业；不得泄露其他租户资源是否存在 |
| 409 | 重复联系请求或岗位状态不允许操作 |
| 422 | 字段校验失败，包括伪造身份字段 |

## 5. 接口字段契约

### 5.1 登录 `POST /auth/login`

请求：

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `role` | `enterprise \| teacher \| student` | 是 | 登录角色 |
| `account` | string | 是 | 企业账号 / 教师工号 / 学生学号 |
| `password` | string | 是 | 口令；只从请求读取用于校验，不入日志 |

登录请求模型仅接受以上三个字段（`extra="forbid"`）：请求体额外携带 `tenant_id / enterprise_id / teacher_id / student_id / student_no` 等身份字段一律返回 422，且在认证查库之前被校验层拒绝、不触达数据库；登录租户只由账号记录确定，不接受客户端指定。

响应在现有字段上增加：

| 字段 | 类型 | 说明 |
|---|---|---|
| `access_token` | string | JWT |
| `token_type` | string | 固定 `bearer` |
| `role` | `enterprise \| teacher \| student` | 后端确认的角色 |
| `tenant_id` | int | 登录态所属租户，仅作展示/审计，不用于后续请求传参 |
| `actor_id` | int | 后端主体主键 |
| `enterprise_id` | int \| null | 企业角色时非空 |
| `student_no` | string \| null | 仅学生角色返回 |
| `expires_in` | int | token 有效秒数，由后端配置生成 |

### 5.2 JD 解析 `POST /enterprise/jobs/parse`

请求：

| 字段 | 类型 | 约束 |
|---|---|---|
| `jd_text` | string | 4–4000 字 |

响应：

| 字段 | 类型 | 来源 |
|---|---|---|
| `parsed_jd.title` | string | 本接口可为空；岗位标题由创建岗位请求提供 |
| `parsed_jd.direction` | string | `engine.candidate_search.parse_jd` |
| `parsed_jd.skill_tags` | string[] | 规则词典命中，不由模型补全 |
| `parsed_jd.education` | string | 固定词表命中，无则空串 |
| `parsed_jd.min_academic_score` | float \| null | 百分制“平均分/成绩”门槛 |
| `parsed_jd.min_gpa` | float \| null | 0–4 绩点门槛；没有同口径学生数据时仅展示、不评分 |
| `parsed_jd.jd_keywords` | string[] | 确定性分词 |
| `engine_version` | string | 解析引擎版本 |
| `warnings` | string[] | 口径或缺失提示；无则空数组 |

### 5.3 创建岗位 `POST /enterprise/jobs`

请求：

| 字段 | 类型 | 约束 |
|---|---|---|
| `title` | string | 2–200 字 |
| `jd_text` | string | 4–4000 字 |

响应：

| 字段 | 类型 | 说明 |
|---|---|---|
| `job_id` | int | 新岗位主键 |
| `title` | string | 岗位名称 |
| `status` | `open` | 创建即发布；关闭动作后续复用同一资源 |
| `parsed_jd` | object | 结构同 5.2 `parsed_jd` |
| `engine_version` | string | 本次解析版本 |
| `created_at` | string | 后端写入时间 |

### 5.4 岗位列表 `GET /enterprise/jobs`

查询参数：

| 字段 | 类型 | 默认 | 约束 |
|---|---|---|---|
| `status` | `open \| closed \| null` | `null` | 不传查全部 |
| `page` | int | 1 | ≥1 |
| `page_size` | int | 20 | 1–100 |

响应：

| 字段 | 类型 | 说明 |
|---|---|---|
| `items[].job_id` | int | 岗位资源 ID |
| `items[].title` | string | 岗位名称 |
| `items[].status` | `open \| closed` | 状态 |
| `items[].parsed_jd` | object | 已保存的引擎解析结果 |
| `items[].created_at` | string | 创建时间 |
| `total` | int | 由 engine 对本次查询结果计数，不由 Vue 计算 |
| `page` | int | 当前页 |
| `page_size` | int | 页大小 |

### 5.5 按岗找人 / 人才检索 `POST /enterprise/candidates/search`

`job_id` 与 `jd_text` 必须且只能提供一个：传 `job_id` 时读取本企业已保存 JD；否则即时解析 `jd_text`。

请求：

| 字段 | 类型 | 必填 | 约束 |
|---|---|---|---|
| `job_id` | int \| null | 二选一 | 本企业岗位资源 ID |
| `jd_text` | string \| null | 二选一 | 4–4000 字 |
| `term` | string \| null | 否 | 最长 20；缺省时由后端按授权学校数据确定 |
| `top_n` | int | 否 | 默认 20，1–100 |
| `major` | string \| null | 否 | 专业精确过滤，最长 80 |
| `skill_tags` | string[] | 否 | 最多 50 项；为附加筛选，不覆盖 JD 技能 |
| `direction` | string \| null | 否 | 方向过滤，最长 80 |

响应：

| 字段 | 类型 | 来源 / 说明 |
|---|---|---|
| `job_id` | int \| null | 使用已保存岗位时非空 |
| `jd` | object | 本次实际用于匹配的结构化 JD |
| `term` | string | 本次画像学期 |
| `engine_version` | string | 候选人编排引擎版本 |
| `score_engine` | string | `recommend.RECOMMEND_ENGINE_VERSION` |
| `candidate_cnt` | int | 授权且通过筛选、实际参与评分的候选人数，由 engine 计算 |
| `items` | CandidateItem[] | 已由 engine 按 `final_score` 降序稳定排序 |
| `note` | string | 空池或数据缺失说明；非空结果可为空串 |

`CandidateItem`：

| 字段 | 类型 | 说明 |
|---|---|---|
| `candidate_key` | string | 32 位不透明令牌；企业侧唯一资源标识 |
| `display_name` | string | 脱敏展示名，不返回完整姓名 |
| `college` | string | 学院 |
| `major` | string | 专业 |
| `grade` | string | 年级 |
| `academic_score` | float \| null | 百分制平均分；不得显示为 4 分制绩点 |
| `final_score` | float | 引擎最终匹配分，原样返回 |
| `dims` | object | 引擎维度分，原样返回；键见下表 |
| `命中` | string[] | `score_job.hit_items` 原样返回 |
| `缺口` | string[] | `score_job.gap_items` 原样返回 |
| `建议` | string[] | `score_job.action_items/advice` 原样组合 |
| `cold_start` | bool | 引擎冷启动标记 |
| `contact_allowed` | bool | 是否已有 `contact` 级授权；不代表直接返回联系方式 |

`dims` 固定基础键为 `major_match: float`、`gpa_gate: float`、`skill_cover: float`、`interest_fit: float`；有测评数据时可有 `soft_skills: float`、`potential: float`。某维度无同口径数据且被排除时，键可缺省，前端不得补 0。

### 5.6 候选人详情 `GET /enterprise/candidates/{candidate_key}`

查询参数：`job_id: int` 必填，`term: string | null` 可选。

响应：

| 字段 | 类型 | 说明 |
|---|---|---|
| `candidate` | CandidateItem | 使用指定岗位重新由 engine 计算，不接收前端回传分数 |
| `profile.skills` | string[] | 获授权画像内的课程/技能证据 |
| `profile.directions` | string[] | 获授权方向数据 |
| `evidence.term` | string | 画像学期 |
| `evidence.engine_version` | string | 匹配引擎版本 |
| `evidence.score_engine` | string | 打分引擎版本 |
| `evidence.source_labels` | string[] | 固定来源标签，如学生成绩、课程记录、测评记录 |

### 5.7 联系候选人 `POST /enterprise/candidates/{candidate_key}/contact`

请求：

| 字段 | 类型 | 约束 |
|---|---|---|
| `job_id` | int | 本企业已发布岗位 |
| `message` | string | 1–500 字；企业联系说明 |

响应：

| 字段 | 类型 | 说明 |
|---|---|---|
| `request_id` | int | 联系请求主键 |
| `status` | `requested` | 仅表示内部请求已创建，不表示对方已同意 |
| `created_at` | string | 后端时间 |
| `note` | string | 固定提示“联系请求已创建，待学校或学生处理” |

重复请求返回 409；不得返回手机号、邮箱、学号或完整姓名。

### 5.8 联系状态回查

联系状态回查共四个 GET 端点，均只返回资源 ID、状态与时间，**不返回留言原文及任何学生 PII**（学号、姓名、手机、邮箱）。

| 接口 | 用途 |
|---|---|
| `GET /enterprise/candidates/{candidate_key}/contact` | 按候选人回查其在本企业下的联系记录（`/contact-status` 为等价别名） |
| `GET /enterprise/candidates/{candidate_key}/contact-status` | 同上，显式命名别名 |
| `GET /enterprise/contacts/{request_id}` | 按联系请求主键回查单条记录 |
| `GET /enterprise/contacts` | 本企业租户内联系记录列表（筛选/审计用） |

#### 5.8.1 鉴权与隔离

- 必须携带 `Authorization: Bearer <token>`；缺失、无效或过期返回 401。
- token 角色必须为 `enterprise` 且含非空 `enterprise_id`，否则返回 403（教师/学生 token 一律 403）。
- 所有查询以 JWT 中的 `tenant_id` 作为 `企业租户编号` 过滤条件；候选人回查还必须通过 `候选人授权` 有效授权校验（`状态='active'`、未过期、JOIN 学生归属一致），跨租户与不存在统一 404，不泄露存在性。
- 查询参数出现身份字段（`tenant_id / enterprise_id / teacher_id / student_id / student_no` 及中文字段别名）返回 422，且不进入数据层；鉴权失败优先于 422（无 token 先 401，角色不符先 403）。

#### 5.8.2 按候选人回查

`GET /enterprise/candidates/{candidate_key}/contact`（或 `/contact-status`）

参数：

| 位置 | 字段 | 类型 | 必填 | 约束与说明 |
|---|---|---|---|---|
| path | `candidate_key` | string | 是 | 候选人资源令牌（不可反推学号） |
| query | `job_id` | int \| null | 否 | ≥1；传入时先校验岗位属于本企业租户，跨租户/不存在返回 404；不传则汇总该候选人在本企业全部岗位下的联系记录 |

响应：

| 字段 | 类型 | 空值 | 说明 |
|---|---|---|---|
| `candidate_key` | string | — | 回显路径中的候选人键 |
| `job_id` | int \| null | 无记录且未传 `job_id` 时为 `null` | 传了 `job_id` 则回显；否则取最新一条记录的 `job_id` |
| `request_id` | int \| null | 无记录时为 `null` | 最新一条联系请求主键 |
| `status` | string | 无记录时为 `none` | 状态枚举，见 5.8.4 |
| `created_at` | string | 无记录时为 `""` | 最新记录创建时间，ISO 8601 |
| `handled_at` | string | 未处理或无记录时为 `""` | 最新记录处理时间，ISO 8601 |
| `has_contact` | bool | 无记录时为 `false` | 是否存在联系记录 |
| `contact` | object \| null | 无记录时为 `null` | 最新一条记录，结构同 `items[]` 元素 |
| `items` | object[] | 无记录时为 `[]` | 全部联系记录（受 `job_id` 过滤） |
| `note` | string | 无记录时为“暂无联系请求” | 状态中文提示，见 5.8.4 |

`items[]` / `contact` 元素字段固定为：`request_id: int`、`job_id: int`、`status: string`、`created_at: string`、`handled_at: string`；不含 `message` / 留言及任何 PII。

排序：按 `创建时间 DESC, 编号 DESC` 排列，`items[0]` / `contact` 即最新状态。

#### 5.8.3 按请求 ID 回查与列表

`GET /enterprise/contacts/{request_id}`

参数：`request_id: int`（path，必填）。

响应：

| 字段 | 类型 | 说明 |
|---|---|---|
| `request_id` | int | 联系请求主键 |
| `job_id` | int | 岗位资源 ID |
| `candidate_key` | string | 候选人资源令牌（经授权记录 JOIN 取得） |
| `status` | string | 状态枚举，见 5.8.4 |
| `created_at` | string | 创建时间，ISO 8601 |
| `handled_at` | string | 处理时间；未处理时为 `""` |
| `note` | string | 状态中文提示 |

不存在或属于其他企业租户统一返回 404（`detail="联系请求不存在或无权查看"`）。

`GET /enterprise/contacts`

参数：

| 字段 | 类型 | 默认 | 约束与说明 |
|---|---|---|---|
| `job_id` | int \| null | `null` | ≥1；仅作本企业租户内的岗位过滤，不单独校验岗位归属，跨租户 `job_id` 自然返回空列表 |
| `candidate_key` | string \| null | `null` | 最长 64；按候选人键过滤 |
| `status` | string \| null | `null` | 仅允许 5.8.4 四个状态值，非法值 422 |
| `limit` | int | 50 | 1–100 |

响应：`items[]` 元素为 `{request_id, job_id, status, created_at, handled_at, candidate_key}`；`total` 为本次返回条数（等于 `len(items)`，非库内总数）；无匹配时 `items=[]`、`total=0`。排序同 5.8.2：`创建时间 DESC, 编号 DESC`。

#### 5.8.4 状态枚举、空值与错误码

状态枚举（数据库 `候选人联系记录.状态`）：

| 值 | 含义 | `note` 固定文案 |
|---|---|---|
| `requested` | 联系请求已创建，待学校或学生处理 | 联系请求已创建，待学校或学生处理 |
| `accepted` | 联系请求已通过 | 联系请求已通过 |
| `rejected` | 联系请求已拒绝 | 联系请求已拒绝 |
| `cancelled` | 联系请求已取消 | 联系请求已取消 |
| `none` | 仅回查接口使用：无任何联系记录 | 暂无联系请求 |

空值口径：无记录时 `status="none"`、`has_contact=false`、`request_id=null`、`job_id=null`（未指定岗位）、`contact=null`、`items=[]`、`created_at=""`、`handled_at=""`；列表无匹配时 `items=[]`、`total=0`。未处理记录 `handled_at=""`，不编造时间。

错误码：

| 状态 | 场景 |
|---|---|
| 401 | 未携带/无效/过期 Bearer token |
| 403 | 非企业角色，或企业 token 缺少 `enterprise_id` |
| 404 | 候选人键无效/授权失效/跨企业租户；指定 `job_id` 不属于当前企业；按 `request_id` 回查不存在或跨租户 |
| 422 | 查询参数携带伪造身份字段；`job_id < 1`、`limit` 越界、`status` 非法枚举、`request_id` 非整数 |
| 500 | 数据库或解析异常（不静默返回空列表） |

## 6. 成绩口径硬约束

项目现有 `recommend.load_student` 的 `gpa` 实际来自 `AVG(成绩.分数)`，是百分制平均分；`candidate_search.parse_jd` 当前把“绩点”和 `gpa` 都按 0–4 解析，两者不能直接比较。

本版处理：

1. 企业 API 外部字段使用 `academic_score` / `min_academic_score`，不把百分制值命名为 GPA。
2. “平均分 80”“成绩要求 80”可进入 `gpa_gate` 的既有百分制计算路径，引擎内部暂沿用 `gpa` 键以减少无关重构。
3. “绩点 3.2”只进入 `min_gpa` 展示与 `warnings`；没有真实同口径学生绩点时，`gpa_gate` 不参与该候选人的权重归一，不得用平均分除以 20 等自行换算。
4. 前端只展示后端字段，不做单位换算，不补默认值，不重新归一化。

## 7. 数据模型

新增脚本：`db/enterprise_b2b.sql`。表名沿用项目中文命名；所有时间由数据库或后端写入。外键均 `InnoDB`，字符集 `utf8mb4`。

### 7.1 `企业`

| 字段 | 类型 | 约束 |
|---|---|---|
| `编号` | BIGINT | PK，AUTO_INCREMENT；即 JWT `enterprise_id` |
| `租户编号` | BIGINT | NOT NULL，UNIQUE，FK → `租户.编号` |
| `企业名称` | VARCHAR(200) | NOT NULL |
| `统一社会信用代码` | CHAR(18) | NULL，UNIQUE；未知不编造 |
| `账号` | VARCHAR(40) | NOT NULL，UNIQUE |
| `口令摘要` | VARCHAR(255) | NOT NULL |
| `状态` | ENUM(`active`,`disabled`) | NOT NULL，默认 `active` |
| `创建时间` | DATETIME | NOT NULL，默认 CURRENT_TIMESTAMP |
| `更新时间` | DATETIME | NOT NULL，ON UPDATE CURRENT_TIMESTAMP |

### 7.2 `企业岗位`

不复用爬虫表 `岗位` / `招聘岗位`：后者缺少可靠企业所有权与发布生命周期，不能混入企业私有岗位。

| 字段 | 类型 | 约束 |
|---|---|---|
| `编号` | BIGINT | PK，AUTO_INCREMENT |
| `租户编号` | BIGINT | NOT NULL，FK → `租户.编号`；来自 JWT |
| `企业编号` | BIGINT | NOT NULL，FK → `企业.编号`；来自 JWT |
| `岗位名称` | VARCHAR(200) | NOT NULL |
| `JD原文` | TEXT | NOT NULL |
| `解析结果` | JSON | NOT NULL；保存引擎结构化结果 |
| `引擎版本` | VARCHAR(64) | NOT NULL |
| `状态` | ENUM(`open`,`closed`) | NOT NULL，默认 `open` |
| `创建时间` | DATETIME | NOT NULL，默认 CURRENT_TIMESTAMP |
| `更新时间` | DATETIME | NOT NULL，ON UPDATE CURRENT_TIMESTAMP |

索引：`uk_enterprise_tenant(企业编号,租户编号)` 唯一约束用于保证归属一致；`idx_job_tenant_status(租户编号,状态,编号)`。

### 7.3 `候选人授权`

| 字段 | 类型 | 约束 |
|---|---|---|
| `编号` | BIGINT | PK，AUTO_INCREMENT |
| `候选人键` | CHAR(32) | NOT NULL，UNIQUE；后端安全随机生成，不含学号 |
| `企业租户编号` | BIGINT | NOT NULL，FK → `租户.编号` |
| `学校租户编号` | BIGINT | NOT NULL，FK → `租户.编号` |
| `学生编号` | BIGINT | NOT NULL，FK → `学生.编号`，永不直接返回企业 |
| `授权级别` | ENUM(`profile`,`contact`) | NOT NULL，默认 `profile` |
| `状态` | ENUM(`active`,`revoked`,`expired`) | NOT NULL，默认 `active` |
| `授权时间` | DATETIME | NOT NULL |
| `到期时间` | DATETIME | NULL |
| `撤销时间` | DATETIME | NULL |

唯一键：`uk_candidate_grant(企业租户编号,学生编号)`。  
索引：`idx_grant_enterprise(企业租户编号,状态,授权级别)`、`idx_grant_school_student(学校租户编号,学生编号)`。

有效授权必须同时满足：`状态='active'` 且（`到期时间 IS NULL OR 到期时间 > 当前时间`）。查询必须 JOIN 学生并同时校验 `学生.编号=候选人授权.学生编号`、`学生.租户编号=候选人授权.学校租户编号`。

### 7.4 `候选人联系记录`

| 字段 | 类型 | 约束 |
|---|---|---|
| `编号` | BIGINT | PK，AUTO_INCREMENT |
| `企业租户编号` | BIGINT | NOT NULL，来自 JWT |
| `学校租户编号` | BIGINT | NOT NULL，来自授权记录 |
| `企业岗位编号` | BIGINT | NOT NULL，FK → `企业岗位.编号` |
| `候选人授权编号` | BIGINT | NOT NULL，FK → `候选人授权.编号` |
| `留言` | VARCHAR(500) | NOT NULL |
| `状态` | ENUM(`requested`,`accepted`,`rejected`,`cancelled`) | NOT NULL，默认 `requested` |
| `创建时间` | DATETIME | NOT NULL，默认 CURRENT_TIMESTAMP |
| `处理时间` | DATETIME | NULL |

唯一键：`uk_contact_job_candidate(企业岗位编号,候选人授权编号)`；索引：`idx_contact_school(学校租户编号,状态,创建时间)`。

## 8. 五类业务智能体职责与交接

| 智能体 | 负责 | 输入 | 输出 | 禁止 |
|---|---|---|---|---|
| 编排 | 意图识别、选择工具、串联结构化结果 | 后端注入的 ctx、用户文本 | 工具调用计划、trace_id | 从文本抠身份；计算数值 |
| 画像 | 在授权范围内调用画像引擎、整理字段 | ctx、授权解析出的内部学生引用 | 结构化画像 | 越权查人；自行换算成绩 |
| 匹配 | JD 规则解析、调用 `score_job`、稳定排序 | JD、已授权画像 | 分数、dims、候选人数、三段式理由 | 调 LLM 生成分数；在前端重排 |
| 招聘 | 岗位创建/关闭、检索请求、联系状态流转 | ctx、job_id、candidate_key | 岗位与联系记录；引用匹配结果 | 修改匹配分；返回私人联系方式 |
| 审核 | 对照引擎载荷逐项回查数字与来源 | 引擎原始结果、生成草稿 | passed/mismatches；失败降级模板 | 用模型“修正”引擎数字 |

交接要求：各节点只传结构化对象和 `trace_id`；引擎原始结果必须保留给审核节点。LLM 不可用或审核连续两次失败时，直接模板化展示引擎字段。

## 9. 代码处置清单

### 保留并复用

| 路径 | 处置 |
|---|---|
| `app/auth.py` | 复用 JWT 与口令校验，新增企业角色和 `require_enterprise` |
| `app/main.py` | 复用应用装配，扩展登录角色并保留企业路由注册 |
| `agents/tools.py` | 只扩展上下文字段；教学工具角色集合不向企业开放 |
| `engine/recommend.py` | 复用 `score_job`；不得另写一套打分公式 |
| `engine/job_search.py`、`rules/direction_keywords.json` | 复用分词与技能方向词典 |
| `engine/candidate_search.py` | 保留确定性解析与排名，补授权后输出、空池 note、人数计算 |
| `app/routers/enterprise.py` | 保留路由文件，替换教师身份和全校扫描逻辑 |
| `web/src/api/http.js` | 复用 JWT 拦截与统一错误处理 |
| `web/src/router/index.js`、`layout/ShellLayout.vue` | 增加企业角色路由和菜单，不复制布局 |
| `db/mysql_schema.sql`、`db/recruit_tables.sql` | 保留存量学生与公共岗位数据，不混入企业私有岗位 |

### 新增 / 改名

| 现状 | 目标 |
|---|---|
| 无企业建表脚本 | 新增 `db/enterprise_b2b.sql` |
| `JDIn` | 改为 `CandidateSearchIn`，支持 `job_id` 与筛选条件 |
| 外部 `gpa` | 改为 `academic_score`；引擎内部键不大规模改名 |
| 企业候选人 `student_no/name` | 改为 `candidate_key/display_name` |
| 无企业 API 封装 | 新增 `web/src/api/enterprise.js` |
| 无企业页面 | 新增工作台、岗位管理、人才检索、候选人详情四个 Vue 视图 |

### 删除 / 退役顺序

本轮并行开发**不物理删除共享旧模块**，避免破坏现有路由与 958 项回归。先从企业主线导航排除宠物、实验室、考公考研、选课、证书等入口；新八页验收后再删除无引用文件。

后续删除候选包括 `web/src/components/Pet*.vue`、`web/src/composables/usePet*.js`、`web/src/views/InterviewLab.vue`、`web/src/components/lab/`。删除前必须由前端做引用扫描、测试交付跑全量回归；本次不得直接删。

## 10. 前端施工契约

第一阶段只做企业垂直切片，学校与学生现有页面暂保留：

1. 登录页增加企业角色；成功进入 `/enterprise`，学校仍进入 `/teacher`，学生仍进入 `/student`。
2. 企业工作台：岗位入口、人才检索入口、最近岗位；无引擎指标时显示“暂无数据”，不做假数字卡片。
3. 岗位管理：JD 输入、解析结果、发布、岗位列表、空/加载/错误状态。
4. 人才检索：选择岗位或粘贴 JD，提交筛选；按返回顺序展示候选人及命中/缺口/建议。
5. 候选人详情：展示维度分、学期、引擎版本、来源标签和联系按钮。
6. 前端禁止发送 `tenant_id / enterprise_id / student_id / student_no`，禁止计算分数、人数、排名或百分比。
7. 后端联调完成前允许页面先成形，但不得用伪造候选人或伪造分数充当真实联调结果；使用真实加载、空态和错误态即可。

建议文件：

- `web/src/api/enterprise.js`
- `web/src/views/EnterpriseDashboard.vue`
- `web/src/views/JobManagement.vue`
- `web/src/views/TalentSearch.vue`
- `web/src/views/CandidateDetail.vue`

## 11. 验收门槛

后端/数据至少覆盖：

- 相同 JD 与画像重复计算，分数、顺序和理由完全一致。
- 无 token 为 401；teacher/student 调企业接口为 403。
- 请求携带伪造身份字段为 422，且不会进入查询。
- 企业 A 不能读取企业 B 岗位、候选人或联系记录；跨租户资源统一 404。
- 无授权、撤销、过期授权均不进入候选人池。
- 候选人响应不含 `student_no`、完整姓名、手机号、邮箱。
- 百分制平均分不与 0–4 绩点直接比较。
- 空池返回 `items=[]`、`candidate_cnt=0`、非空 `note`。
- 所有返回数值可在引擎原始结果中逐项回查。

前端至少覆盖：

- 三角色路由与菜单不串角色。
- 搜索、空结果、接口失败、token 失效均有可见状态。
- 候选人顺序与 API 完全一致，页面不二次排序。
- `cd web && npm run build` 通过。

合并后由测试交付运行：`.venv\Scripts\python.exe -m pytest tests -q`，完整输出回归结果。
