# 启航 AI 助手诊断与优化方案

> 研究日期：2026-11-25。纯只读研究产出，未改动任何业务代码。
> 所有结论带 `文件:行号` 证据。本文给主控 agent 直接派活用，不写营销话术。
> 相关铁律：数值只出自确定性引擎（`AGENTS.md` 铁律 1）；身份只来自 JWT（铁律 2）；租户隔离在数据层（铁律 3）。

---

## 一、现状架构：一条消息从输入到出答案

### 1.1 文字版调用链

```
[浏览器] web/src/views/Assistant.vue:244        role = currentRole()  ← 只读 localStorage，仅影响示例/placeholder
   │  POST /chat/stream  (SSE)                    Assistant.vue:636 额外发 deep_thinking（后端忽略，见 6.1）
   ▼
[网关] app/routers/chat.py:66-101               stream_chat()  ← 只做 SSE 包装与审计，不碰业务
   │  chat_service.handle_stream(...)
   ▼
[会话层] app/chat_service.py:216-261            配额 → 定会话 → 取历史 → 转发事件 → 落库
   │  graph.run_chat_stream(ctx, query, ...)     chat_service.py:249
   ▼
[编排层] agents/graph.py:1767+                  LangGraph: plan → tool → draft → critic → accept/fallback
   │
   ├─ plan_node  agents/graph.py:271-362        ★ 角色在这里分叉
   │     :277  _is_chitchat → chitchat          （寒暄不取数）
   │     :281  _navigate_target → navigate      （「打开某页」确定性导航）
   │     :292  auto_plan（AGENT_MODE=auto）     （模型选工具，失败回退确定性路由）
   │     :307  if ctx.actor_type == "student" → student_agent.personal_tool(...)
   │     :336  if ctx.actor_type == "teacher" → _teacher_campus_tool / teacher_agent.plan_teacher
   │     :341  kb_search / :350 run_workflow / :353 web_search
   │     :357  学生兜底 student_agent.default_tool
   │     :362  教师兜底 teacher_agent.plan_teacher
   │
   ├─ tool_node  agents/graph.py:601-641        → _dispatch(ctx, name, args)
   │     _dispatch  agents/graph.py:494-598     ★ 38 个工具名的唯一入口
   │     （身份只用 ctx；args 里塞别人学号无效 —— 铁律 2 的兜底）
   │
   ├─ draft_node  agents/graph.py:1352          LLM 组织语言 / 无法用模型时走模板
   │     _template_draft  agents/graph.py:645   模板稿（无 LLM 也可读）
   │     _llm_draft       agents/graph.py:1276  只允许直引工具结果里的数
   │
   ├─ critic_node agents/graph.py:1436          ★ 数值核验（纯规则，不是模型自查）
   │     agents/critic.py:1-70                  Claim 抽取 + FUZZY_WORDS 拦截 + 容差 1e-6
   │     MAX_RETRY = 2  agents/critic.py:18     超限 → fallback_node（模板降级）
   │
   └─ accept / fallback  agents/graph.py:1479 / 1467
   ▼
[返回] graph.py:1744-1764                       answer / verdict / tool_name / citations / suggested_followups / navigate
   ▼
[落库] chat_service.persist_turn  app/chat_service.py:153-184   写两条消息 + 摘要（规则拼装，不调模型）
```

### 1.2 谁说了话、谁定了数

| 环节 | 谁定 | 证据 |
|---|---|---|
| 选哪个工具 | 关键词表（确定性）或 LLM（`AGENT_MODE=auto`），后者失败回退前者 | `graph.py:292-296`、`graph.py:271` |
| 取什么数 | **工具层**，SQL 直查 + 引擎计算 | `graph.py:494-598` → `agents/tools.py` |
| 身份范围 | **FastAPI 从 JWT 解析后写入 ctx**，工具层只用 ctx | `app/auth.py:243-270`、`graph.py:495-499` |
| 数字怎么写进答案 | LLM 只能引用工具结果里的数；模板稿兜底 | `graph.py:1276`、`graph.py:1245-1263` |
| 数字是否可信 | **critic 纯规则回查**，不一致即驳回重写，2 次后降级模板 | `graph.py:1436`、`critic.py:16-20` |
| 会话隔离 | 会话按 `租户+角色+主体编号` 三元组归属 | `chat_service.py:87-89`、`chat.py:280-283` |

**结论：数值链是完整的，这条铁律守住了。** 缺的不是「数字可信」，而是「该取的数据有没有工具能取」。

### 1.3 教师与学生是不是同一条 pipeline

**是同一条图，但在 `plan_node` 分叉成两套工具集。**

| 维度 | 学生 | 教师 |
|---|---|---|
| 分叉点 | `graph.py:307` → `student_agent.personal_tool` | `graph.py:336` / `:362` → `teacher_agent.plan_teacher` |
| 路由表 | `agents/student_agent.py:24-63`（15 条） | `agents/intents.py:22-70`（20 条） |
| 兜底 | `student_agent.default_tool` `:224-230`（岗位推荐 / 技能 / 预警） | `class_overview` `teacher_agent.py:177` |
| 越权拦截 | `_require_student` + `_resolve_self`（只用 ctx） | `_require_class` + `_fetch_student`（租户 + 任教范围） |
| LLM 可自主调用的工具 | `auto_plan._STUDENT_TOOLS` `:273` | `auto_plan._TEACHER_TOOLS` `:266`（合计 39 个，`:283`） |

**角色进入上下文的位置**：不在提示词里，而在 `ToolContext.actor_type`（`app/auth.py:203-211`），由 `plan_node` 与 `_dispatch` 直接读取决定工具集与取数范围。这是正确的设计——角色不是一个可以被模型说服的字符串。

---

## 二、学生端真实能力清单

### 2.1 能答的（逐类给证据）

| 能力 | 触发词（代表） | 工具 | 证据 |
|---|---|---|---|
| 本人学业预警 | 预警 / 挂科 | `my_warning` | `student_agent.py:24-63` 表末兜底、`tools.py my_warning` |
| 本人成绩单 | 成绩 / 绩点 / 均分 | `my_grades` | `student_agent.py:45` |
| 学业预测 | 预测 / 下学期 / 会不会挂 | `my_forecast` | `student_agent.py:41` |
| 岗位推荐 | 推荐 / 岗位 / 工作 | `my_recommendations` | `student_agent.py:226-227` |
| 能力差距 | 差距 / 缺口 | `my_elective_advice` / `career_gap` | `student_agent.py:43-44` |
| 选课建议 | 选课 / 补什么课 | `my_elective_advice` | `student_agent.py:43-44` |
| 软技能测评 | 测评 / 软技能 | `my_assessment` | `student_agent.py:48` |
| 报考胜算 | 竞争力 / 上岸 / 考公 | `my_career_forecast` | `student_agent.py:49` |
| 面试记录 | 面试记录 / 面过几场 | `my_interviews` | `student_agent.py:29-30` |
| 面试题库 | 面试题 / 会问什么 | `question_bank_lookup` | `student_agent.py:27-28` |
| 国考职位 / 招考公告 | 职位表 / 招考 | `exam_positions` / `exam_notices` | `student_agent.py:33-35` |
| 考证推荐 | 考证 / 四六级 / 教资 | `cert_guide` | `student_agent.py:57-60` |
| 竞赛 | 竞赛 / 挑战杯 | `competition_guide` | `student_agent.py:54` |
| 职业规划 | 规划 / 怎么准备 | `my_career_guide` | `student_agent.py:61` |
| 校园行为洞察 | 图书馆 / 考勤 / 消费 | `my_campus_insight` | `intents.py:75-78`、`graph.py:318` |
| 通知 / 已读 | 通知 / 全部已读 | `my_notices` / `mark_notices_read` | `student_agent.py:51-53` |
| 知识库 / 联网 / 工作流 | 制度 / 联网 / 工作流 | `kb_search` / `web_search` / `run_workflow` | `graph.py:341-355` |
| 页面导航 | 打开某页 | `navigate` | `graph.py:281-283` |

### 2.2 答不了的

| 问题 | 实际路由结果 | 证据 |
|---|---|---|
| 「我上次面试为什么低分」 | 兜底到 `my_warning`（答成学业预警） | 实测：`personal_tool` 无命中 → `default_tool` `student_agent.py:230` 返回 `my_warning` |
| 「我面试失分在哪」 | 同上 | 同上 |
| 「为什么我的面试分数低」 | **命中 `student_grades`**（把面试分当课程成绩） | `student_agent.py:45` 的「分数」 |
| 「我的岗位就绪度多少」 | 无命中 → 兜底预警 | 助手未接 `readiness`（`grep readiness agents/tools.py` 为空） |
| 「我能力成长了多少」 | 无命中 | 助手未接 `passport` |
| 「我这学期的低谷在哪」 | 无命中 | 助手未接 `campus_insight` 的深度维度（仅 `my_campus_insight` 概览） |

---

## 三、教师端真实能力清单

### 3.1 能答的

| 能力 | 触发词 | 工具 | 证据 |
|---|---|---|---|
| 班级概貌（含 risk top5） | 概貌 / 整体情况 / 情况怎么样 | `class_overview` | `intents.py:84-85`、`tools.py:751-756` |
| 预警名单 | 预警 / 风险名单 / 名单 | `warning_list` | `intents.py:28` |
| 预警阈值 | 阈值 / 门槛 | `warning_thresholds` | `intents.py:23` |
| 班级名册 | 名册 / 有哪些学生 | `class_roster` | `intents.py:26-27` |
| 班级列表 | 有哪些班 / 各班人数 | `class_list` | `intents.py:24` |
| 学生画像 | 画像 / 四维 | `student_profile` | `intents.py:41` |
| 学生成绩单 | 成绩 / 分数 | `student_grades` | `intents.py:60` |
| 班级排名 | 排名 / 名次 / 班级平均 | `class_grades_rank` | `intents.py:58-59` |
| 学业预测 | 预测 / 下学期 | `student_forecast` | `intents.py:61` |
| 能力差距 | 差距 / 缺口 / 岗位要求 | `career_gap` | `intents.py:42` |
| 生涯规划 | 生涯规划 / 班级规划 | `teacher_career_search` | `intents.py:43-44` |
| 班级行为洞察 | 班级画像 / 图书馆 / 考勤 | `class_campus_insight` | `intents.py:33-36` |
| 逐生行为洞察 | 借阅 / 到馆 / 消费 | `student_campus_insight` | `intents.py:38-40` |
| 招考 / 职位 / 岗位搜索 | 招考公告 / 职位表 / 岗位 | `exam_notices` / `exam_positions` / `search_jobs` | `intents.py:46-55` |
| 知识图谱 | 专业学什么 / 技能 | `kg_major_skills` / `kg_skill_jobs` / `kg_path` | `intents.py:62-66` |
| 助手质量指标 | （前端按钮，非对话） | `GET /chat/metrics` | `chat.py:349-398` |

### 3.2 重点判断：两个关键问题

**「我们班谁最需要干预」——有数据，但路由靠巧合。**

- 词表里**没有任何**「最需要干预 / 最需要关注 / 风险最高」的触发词。实测：该问句不命中任何工具，落到 `teacher_agent.py:177` 的兜底 `class_overview`。
- 而 `class_overview` 恰好返回 `top5`（`tools.py:751-756`，按 `risk_score` 降序，含姓名与预警等级）——所以**能答出来，但靠兜底撞上**。
- 如果问法是「班里哪些同学该重点关注」，同样不命中，同样靠兜底。只要问法里带了别的词（比如「重点关注名单」含「名单」），就会被 `warning_list` 抢走（`intents.py:28`），返回的是预警名单而非风险排序。
- **判定：能力存在（`top5` 是引擎算的），但缺少「按风险排序取前 N」的显式意图与工具**。

**「这个专业今年去向如何」——只能给意向分布，给不了去向。**

- 命中 `intents.py:85` 的「去向」→ 兜底 `class_overview`。
- `class_overview` 里有「就业意向分布」（`tools.py:717` 文档字符串），但那是**意向填报**，不是**实际去向**。
- 真正的去向需要「毕业生去向 / 就业统计」数据，而库内**没有这张表**（未在 `db/*.sql` 中找到去向类表）。`engine/teacher_career.build_class_career_report` 输出的也是意向分布（`engine/teacher_career.py:170-180`）。
- **判定：问「去向」会得到「意向分布」，属于口径混淆，必须显式纠正措辞。**

---

## 四、学生端缺口（按严重度排序）

### S1｜面试失分无法归因（最致命）

- **缺什么**：`engine/attribution.py`（失分溯源）、`engine/readiness.py`（岗位就绪）、`engine/passport.py`（成长护照）三套能力**完全没有接进助手**。
- **暴露在哪**：`grep -n "attribution\|readiness\|passport" agents/tools.py` → 无结果；`agents/graph.py:494-598` 的 `_dispatch` 里没有对应工具名。
- **用户感知**：问「我上次面试为什么低分」，因为 `student_agent.py:24-63` 无匹配词，走 `:230` 兜底 `my_warning`，答出一段学业预警——答非所问，且看起来像系统搞错了人。问「为什么我的面试分数低」更糟，`student_agent.py:45` 的「分数」把它劫持到 `student_grades`，拿课程成绩回答面试问题。
- **改哪个文件**：`agents/tools.py` 新增 `my_interview_attribution(ctx, session_id=None)`，内部调 `engine/attribution.attribute()` 与 `app/routers/interview_lab.py:attribution` 同一份引擎；`agents/student_agent.py:24-63` 加路由词（「面试为什么低分」「失分」「面试扣分」「面试复盘」）；`agents/graph.py:582` 附近加 dispatch 分支；`agents/auto_plan.py` 三处同步（注册表 / 分发 / EXECUTABLE）。

### S2｜面试分被误判成课程分

- **缺什么**：路由词冲突。「分数」「成绩」这两个词在 `student_agent.py:45` 归成绩单，但它们同样出现在面试语境。
- **暴露在哪**：`student_agent.py:45`；实测「为什么我的面试分数低」命中 `student_grades`。
- **用户感知**：问面试，得到的是「数据库原理 88 分」这种课程成绩，学生会以为系统没听懂。
- **改哪个文件**：`student_agent.py:73-135` 的 `personal_tool` 增加前置复合规则——句中同时出现「面试」+「分/成绩/低分」时优先返回面试类工具（与 `:87-98` 已有的复合规则同款写法）。

### S3｜岗位就绪度问不到

- **缺什么**：`engine/readiness.assess()` 未接入。
- **暴露在哪**：`agents/tools.py` 无 readiness 引用；`graph.py:494-598` 无对应 dispatch。
- **用户感知**：问「我离这个岗位还差什么」，`student_agent.py:43-44` 的 `my_elective_advice` 会给选课建议（近似但不等于就绪度），且没有「命中/缺口/被埋没的资产」这套证据分级。
- **改哪个文件**：`agents/tools.py` 新增 `my_readiness(ctx, job_id=None)`；`student_agent.py` 加词（「就绪度」「匹配度」「我差什么」）；`graph.py` + `auto_plan.py` 同步。

### S4｜能力成长问不到

- **缺什么**：`engine/passport.build_passport()` 未接入。
- **暴露在哪**：同上，无引用。
- **用户感知**：问「我练面试有进步吗」，答「面试记录」列表（`my_interviews`），只有分数没有趋势。
- **改哪个文件**：`agents/tools.py` 新增 `my_passport(ctx)`；`student_agent.py:29-30` 的 `my_interviews` 词表旁加「进步 / 提升 / 趋势 / 成长」。

### S5｜深度思考开关是死接线

- **缺什么**：`ChatIn`（`app/schemas.py:41-48`）没有 `deep_thinking` 字段，前端 `Assistant.vue:636` 发了但被 Pydantic 静默丢弃。前端自己在 `Assistant.vue:311` 写着「等待后端支持 brain 多步规划」。
- **暴露在哪**：`schemas.py:41-48` 字段表；`Assistant.vue:311`、`:636`。
- **用户感知**：打开「深度思考」后行为无任何变化，属于**界面承诺了但没兑现**。
- **改哪个文件**：`app/schemas.py:41` 加 `deep_thinking: bool = False`；`graph.py:1666` 把该字段并入 brain 触发条件；或从界面移除该开关（二选一，不要留着悬空）。

### S6｜多意图合并只按关键词判，且默认关

- **缺什么**：`brain.should_run`（`agents/brain.py:91-114`）只在出现「并且/同时/顺便/对比…」等 22 个标记词时才启用；`BRAIN` 默认 `auto`。
- **暴露在哪**：`brain.py:101-106`。
- **用户感知**：问「我的成绩和岗位差什么，顺便看看要补什么课」，会走 brain；但问「看一下我成绩还有岗位」，没有标记词，只走单工具，只答一半。
- **改哪个文件**：`brain.py:101-106` 的标记词表可扩充；或在 `graph.py:271` 之后加「一句话里出现 ≥2 个不同工具的意图词」的判定。

### S7｜引用与可回溯只覆盖外部资料

- **缺什么**：`citations` 只在 `kb_search` / `web_search` 时有值（`graph.py:1759`），校内数据工具返回的 `source_table` 不进入引用清单。
- **暴露在哪**：`graph.py:1759`；`Assistant.vue:84-86` 只在 `msg.citations.length` 时渲染出处。
- **用户感知**：问「我们班预警几个人」，答案没有「来源：预警表 / 引擎 warning-v1」这类标注，与创新全景页逐卡标 `source_table` + `engine_version` 的口径不一致。
- **改哪个文件**：`agents/tools.py` 各工具已在 `_audit_call` 里带工具名；可在 `graph.py:1743-1763` 拼一份 `data_sources`（工具名 + 引擎版本 + 表名），前端 `Assistant.vue:84` 复用同一处渲染。

### S8｜助手不用「创新全景」那套可回溯口径

- **缺什么**：`engine/innovation.build_overview` 完全未被助手引用（`grep engine.innovation agents/ app/ --include=*.py` 只命中 `app/routers/innovation.py` 自身）。
- **暴露在哪**：同上。
- **用户感知**：创新全景页能指着每个数字说「来源表、引擎版本、截至日期」，助手说同样的话却给不出来。
- **改哪个文件**：`agents/tools.py` 新增 `innovation_overview(ctx)` 薄封装（内部调 `engine.innovation.build_overview`，透传 role/tenant/identity）；`student_agent.py` 加「数据来源 / 这些数字哪来的 / 可信吗」类词。

---

## 五、教师端缺口（按严重度排序）

### T1｜「谁最需要干预」缺显式意图与工具

- **缺什么**：没有「按风险排序取前 N 名学生」的意图词与专用工具；只有兜底 `class_overview` 恰好带 `top5`。
- **暴露在哪**：`agents/intents.py:84-85`（`overview` 词表无此类词）；`agents/teacher_agent.py:177` 兜底；`tools.py:751-756` 提供 top5。
- **用户感知**：问「我们班谁最需要干预」，答案能出来但组织方式不固定——有时被 `warning_list` 抢走（含「名单」时），返回的是预警名单而非风险排序；有时答案里根本不提 top5，只给人数与均分。
- **改哪个文件**：`agents/intents.py:22` 的 `tools` 表新增 `"class_risk_rank": ["最需要干预","最需要关注","重点关注","风险最高","优先干预","先管谁"]`（放在 `warning_list` **之前**，避免被「名单」抢走）；`agents/teacher_agent.py` 与 `graph.py:494` 加同名 dispatch，内部复用 `engine.warning.compute_class` 按 `risk_score` 排序取前 5。

### T2｜「去向」被当成「意向」

- **缺什么**：库里没有毕业生去向数据，但词表把「去向」指向 `class_overview`，而后者只给意向分布。
- **暴露在哪**：`intents.py:85`；`tools.py:717`（只叫「就业意向分布」）。
- **用户感知**：教师问「这个专业今年去向如何」，得到「考公 12 人、考研 8 人」——这是**意向填报**，不是**实际去向**。教师会误以为学生真的去了这些地方。
- **改哪个文件**：不新增数据源的前提下，最小修法是改口径说明——`tools.py:class_overview` 的返回里把字段名从易混淆的表述改为「就业意向分布（学生自填，非实际去向）」，并在 `agents/graph.py` 的模板稿里同步；若要真答「去向」，需另建毕业生去向表（列入 P2）。

### T3｜班级聚合能力在助手侧缺一半

- **缺什么**：`engine/teacher_career.build_class_career_report`（`engine/teacher_career.py:150-190`）能输出班级人数/预警率/均分/意向分布/岗位匹配摘要，但助手侧只有 `career_gap` 与 `teacher_career_search` 两个入口（`intents.py:42-44`），没有「班级生涯报告」整体问法。
- **暴露在哪**：`intents.py:43-44`；`teacher_career.py:150`。
- **用户感知**：问「给我这个班的生涯报告」，`teacher_career_search` 的触发词是「生涯规划 / 规划查看 / 班级规划」，不含「报告」，大概率落到兜底 `class_overview`，拿不到岗位匹配摘要。
- **改哪个文件**：`intents.py:43-44` 补「生涯报告 / 班级报告 / 生涯摘要」；`agents/tools.py` 加 `class_career_report(ctx, class_name)` 薄封装调 `build_class_career_report`。

### T4｜跨班对比做不到

- **缺什么**：所有班级级工具都是**单班**入参（`teacher_agent.py:221` 的 `class_name` 一次一个）；没有一个工具接收 `class_names: list`。
- **暴露在哪**：`teacher_agent.py:194`（`_extract_class_name` 只取一个）；`graph.py:459` `_default_class` 只给一个班。
- **用户感知**：问「我带的两个班哪个预警多」，只会答其中一个班（或默认班），教师得问两遍再自己比。
- **改哪个文件**：`agents/tools.py` 加 `class_compare(ctx, class_names)`，内部循环调 `warning.compute_class` 再聚合；`teacher_agent.py:194` 支持抠多个班级名；`intents.py` 加「对比 / 比较 / 哪个班」类词（注意：`brain.py:102` 的「对比」已会触发 brain，但 brain 只是多步调用单班工具，仍答不了一次性对比）。

### T5｜教师看不到学生面试表现

- **缺什么**：教师端**没有**任何面试相关工具（`intents.py:22-70` 全表无「面试」）。
- **暴露在哪**：`intents.py:22-70`；`auto_plan._TEACHER_TOOLS` `:266-272`。
- **用户感知**：问「我们班学生模拟面试练得怎么样」，无词命中，兜底 `class_overview`，答班级学业概貌，完全不提面试。
- **改哪个文件**：`agents/tools.py` 加 `class_interview_summary(ctx, class_name)`（按 `面试会话` 表按班聚合场次/均分/完成率，走租户 + 任教范围校验）；`intents.py` 加「面试 / 模拟面试 / 面试练习」到 `tools` 表。**注意**：设计文档 `docs/创新点板块设计方案.md:36` 明确「教师端不返回面试原文」，聚合统计可以，原文与逐题点评不行。

### T6｜教师端没有「预警原因」下钻

- **缺什么**：`warning_list` 返回名单（等级 + 风险分），但没有「为什么被预警」的逐项依据；`student_profile` 有四维标签但不含预警原因链。
- **暴露在哪**：`tools.py:warning_list`、`intents.py:28`、`:41`。
- **用户感知**：问「张三为什么被预警」，`student_profile` 会给画像，但答不出「哪门课挂了几次、出勤多少、触发哪条阈值」。
- **改哪个文件**：`agents/tools.py` 新增 `student_warning_reason(ctx, student_no)`，内部复用 `engine/warning.py` 已有的 `compute_student` 明细（该函数已算出 `coverage` 与触发项，见 `tools.py:755` 引用的 `item["risk_score"]`/`item["coverage"]`）；`intents.py` 加「为什么预警 / 预警原因 / 触发」类词。

### T7｜教师质量指标只能看，不能用于改进

- **缺什么**：`GET /chat/metrics`（`chat.py:349-398`）只有总次数/降级率/好评率，没有「哪类问题答得差」的按工具维度拆分。
- **暴露在哪**：`chat.py:360-377` 的 SQL 只按动作聚合，未按 `详情.tool` 分组。
- **用户感知**：教师看到降级率 18%，但不知道是哪个工具、哪类问题在降级，无法针对性改进。
- **改哪个文件**：`chat.py:360-377` 的 SQL 加 `JSON_EXTRACT(详情,'$.tool')` 分组（数据已在 `graph.py:1732` 的审计详情里，无需新增埋点）。

### T8｜教师的「深度思考」同样悬空

- **缺什么**：与学生端同一个问题（见 S5），`ChatIn` 无 `deep_thinking` 字段。
- **暴露在哪**：`schemas.py:41-48`；`Assistant.vue:311` 的提示文案对两端一致。
- **用户感知**：教师打开开关也无任何变化。
- **改哪个文件**：同 S5。

---

## 六、已发现但被闲置的能力（死代码 / 未接线）

> 这一节单列，因为这些不是「缺能力」，而是「有能力但没接上」，改造成本远低于新建。

### 6.1 `deep_thinking` 参数：前端发了，后端不认

- 前端 `Assistant.vue:636` 发送 `deep_thinking: Boolean(deepThinking.value)`。
- 后端 `ChatIn`（`app/schemas.py:41-48`）无该字段，Pydantic 默认忽略未知字段。
- 前端自己承认：`Assistant.vue:311` 文案「深度思考已开（等待后端支持 brain 多步规划）」。
- **判定：明确死接线。** 要么接上（`schemas.py` 加字段 + `graph.py:1666` 并入 brain 判定），要么从界面移除。

### 6.2 `engine/innovation.py`：完整的可回溯口径，助手不用

- `engine/innovation.build_overview`（`engine/innovation.py` 约 520 行）已实现「每张卡带 `source_table` + `engine_version` + `as_of` + `available/value`」的完整契约。
- 助手侧零引用（`grep engine.innovation agents/ app/` 仅命中 `app/routers/innovation.py` 自身）。
- **判定：能力闲置。** 接一个薄封装即可让助手答「这些数字哪来的」，无需新写口径。

### 6.3 `engine/teacher_career.build_class_career_report`：班级聚合已就绪，助手未接

- 函数在 `engine/teacher_career.py:150`，输出含 `class_summary`（人数/预警数/预警率/均分/意向分布/岗位匹配 top）。
- `intents.py:43-44` 只有 `teacher_career_search` 一个入口，且触发词是「生涯规划」类，不含「报告」。
- **判定：半接线。** 补词 + 补薄封装即可。

### 6.4 面试实验室的 7 项能力：全部只在 REST 层，助手不可达

`app/routers/interview_lab.py` 提供：圆桌评审（`:1` 文件头注释列了 7 项）、失分溯源、同辈分位、群面、能力护照、岗位就绪、面试官视角。**没有一项**被 `agents/tools.py` 引用。

- **判定：能力孤岛。** 这是本方案最大的改造空间——不是没做，是做完了但只有页面能看，助手答不出来。

### 6.5 `engine/brain.py` 的记忆写入：只在大脑路径生效

- `agent_memory.add` 只在 `brain.py:542` / `:594`（记忆写入节点）被调用。
- 普通图路径（`graph.run_chat`）不写记忆，只读会话历史（`chat_service.py:103-118`）。
- **判定：设计如此，但需注意**——用户问「记住我喜欢数据分析岗」，只有走 brain 才会被记住；普通路径会答「我没法长期记住」。若演示需要「助手记住偏好」，需在 `graph.py` 加一条「明确说记住」的显式路由到 brain。

---

## 七、优先级方案

### P0（演示前必做，1-2 处改动补上体感）

**P0-1｜面试失分归因接进助手（对应 S1 + S2）**

- 改动文件：`agents/tools.py`（新增 `my_interview_attribution`）、`agents/student_agent.py:24-63`（加词 + 前置复合规则）、`agents/graph.py:582` 附近（dispatch）、`agents/auto_plan.py`（三处同步）。
- 验收：学生问「我上次面试为什么低分」，返回**具体课程名 + 该课分数 + 分位**，且这些数字与 `engine/attribution.attribute()` 的 `items` 逐条对得上；问「为什么我的面试分数低」不再返回课程成绩。
- 不做的风险：这是评委最容易问的一句话（「AI 能不能解释我的面试」），现在答成学业预警，属演示现场事故。

**P0-2｜修 `deep_thinking` 死接线（对应 S5 + T8）**

- 改动文件：`app/schemas.py:41`（加字段）+ `agents/graph.py:1666`（并入 brain 判定），或直接从 `Assistant.vue:141-145` 移除开关。
- 验收：打开开关后，问「我的成绩和岗位差什么，顺便看看补什么课」，`tool_name` 或 `planner` 与关闭时不同（走 brain）；或界面上不再有这个按钮。
- 不做的风险：评委点一下开关发现毫无变化，且界面文案自己写着「等待后端支持」——这是自曝未完成。

**P0-3｜「去向」口径纠正（对应 T2）**

- 改动文件：`agents/tools.py:class_overview` 的返回字段说明 + `agents/graph.py` 模板稿。
- 验收：教师问「这个专业今年去向如何」，答案里明确出现「学生自填意向，非实际去向」的限定语，不再让教师误读。
- 不做的风险：教师把意向当成就业结果汇报给上级，属口径事故。

### P1（锦上添花，演示后 1-2 周）

- **P1-1｜岗位就绪度接入（S3）**：`agents/tools.py` 加 `my_readiness`，复用 `engine/readiness.assess`。验收：问「我离数据分析师还差什么」返回 proven/hidden/claimed/weak/gap 五态计数，与 `interview_lab` 页面同数值。
- **P1-2｜能力护照接入（S4）**：加 `my_passport`，复用 `engine/passport.build_passport`。验收：问「我练面试有进步吗」返回首末场分差与趋势，与 PassportView 一致。
- **P1-3｜教师风险排序专用工具（T1）**：`intents.py` 加 `class_risk_rank` 词条并排在 `warning_list` 前。验收：教师问「我们班谁最需要干预」返回 5 个**具体学生姓名 + 风险分 + 预警等级**，且这 5 人能在预警表里按 `risk_score` 对上。
- **P1-4｜助手答案带数据来源（S7 + S8）**：`graph.py:1743-1763` 拼 `data_sources`，前端 `Assistant.vue:84` 复用引用区渲染。验收：任一校内数据回答下方显示「来源：成绩表 · grades-v1 · 截至 2026-11-25」，与创新全景页同口径。
- **P1-5｜教师班级生涯报告（T3）**：薄封装 `build_class_career_report`。验收：问「给我这个班的生涯报告」返回人数/预警率/均分/意向分布/岗位匹配 top，数值与 `teacher_career` 引擎输出一致。

### P2（长期）

- **P2-1｜跨班对比（T4）**：需改工具签名支持多班，改动面较大。
- **P2-2｜教师面试聚合（T5）**：需新建按班聚合工具，并严格遵守「不返回原文」的隐私边界（`docs/创新点板块设计方案.md:36`）。
- **P2-3｜预警原因下钻（T6）**：复用 `engine/warning.compute_student` 明细，收益明确但非演示必需。
- **P2-4｜按工具维度的质量指标（T7）**：SQL 加一个 group by 即可，但需先有足够量级的审计数据。
- **P2-5｜毕业生去向表**：新建业务表，属独立立项（与「投递记录」表同级别）。**在此之前，任何「去向」类回答都必须带口径限定语（见 P0-3）。**
- **P2-6｜助手主动记忆**：在 `graph.py` 增加「记住某事」的显式路由到 brain 路径（`brain.py:542` 已有写入能力）。

---

## 八、附：关于「投递记录」表的说明

课题约束提到该表由另一 agent 建设中（表名 `投递记录`，接口前缀 `/applications`）。本方案的 **P0 不依赖它**——P0 三项全部基于已存在的引擎与数据表（`engine/attribution.py`、`app/schemas.py`、`agents/tools.py`）。若该表在演示前就绪，可新增 P1 级工具 `my_applications`（学生端）与 `class_application_stats`（教师端，仅聚合），但需要另行确认隐私边界与核验状态口径，不在本方案展开。

---

## 九、一句话结论

**最致命的一处缺口：学生问「我上次面试为什么低分」时，助手答的是学业预警（或课程成绩）——系统做完了失分溯源、岗位就绪、能力护照三大引擎，却没有一个接进对话入口，导致演示中最容易被问到的问题答错方向。**
