-- ============================================================
-- db/enterprise_b2b.sql —— 校企 B2B 企业侧四表（契约 v1 §7）
-- 日期：2026-12-06    维护：数据工程师
-- 依据：docs/校企B2B-MVP架构契约-v1.md §6（成绩口径）/§7（数据模型）/§11（验收）
--
-- 内容：企业 / 企业岗位 / 候选人授权 / 候选人联系记录
-- 风格：与 db/mysql_schema.sql 一致 —— 全中文命名、反引号、
--       InnoDB + utf8mb4_unicode_ci、CREATE TABLE IF NOT EXISTS 幂等。
-- 边界：本脚本只新增表；不改、不删任何既有表、不灌入任何业务数据。
--       企业账号、授权、联系记录一律由后端在真实流程中写入。
--
-- 字段口径（契约 §6，数据库层不做任何单位换算）：
--   1) recommend.load_student 返回的 `gpa` 键实际来自 AVG(成绩.分数)，
--      是百分制平均分（成绩.分数 DECIMAL(5,2)，0–100），不是 0–4 绩点。
--   2) 企业 API 对外用 academic_score / min_academic_score 命名百分制
--      平均分口径；引擎内部键名沿用 gpa（契约 §6.2），只改外键名。
--   3) “绩点 3.2”类门槛只进 min_gpa 展示与 warnings；无同口径学生绩点
--      数据时 gpa_gate 不参与该候选人权重归一，禁止“平均分÷20”等换算。
--   4) 本四表不存任何分数列：分数真相源在 成绩.分数 与 engine；
--      企业岗位.解析结果 原样保存 engine 解析 JSON，配套 引擎版本 列
--      记录产生它的引擎版本，任何人不得改写。
--
-- 关键设计说明（§7 两处工程化落地，已向架构师报备待复核）：
--   A) 契约 §7.2 的 uk_enterprise_tenant(企业编号,租户编号) 若按字面建成
--      企业岗位 上的唯一约束，一家企业只能存 1 个岗位，与 §11/G1
--      “发布岗位、岗位列表分页”冲突。故落地为：企业 表带
--      UNIQUE(编号,租户编号)，企业岗位 以复合外键
--      (企业编号,租户编号)→企业(编号,租户编号) 实现“岗位归属企业、
--      企业归属该租户”的库级一致 —— 归属保证不变，一企多岗可行。
--   B) 候选人授权 同理带 UNIQUE(编号,学校租户编号)，供 联系记录 复合
--      外键引用，库级保证“联系记录的学校租户与授权记录一致”。
--   C) “学生归属学校租户”的库级约束需在存量 学生 表加
--      UNIQUE(编号,租户编号)（属存量表结构变更），本轮不动存量表；
--      按契约 §7.3 由查询侧 JOIN 双条件保证（见文末 SQL 示例），
--      是否升级为库级约束留待架构师决定。
--
-- 候选人键：CHAR(32) 不透明令牌，后端用安全随机数（secrets.token_hex(16)）
--   生成，与学号/姓名无任何编码关系、不可反推；学号只存在于 学生.学号，
--   本四表不含学号、姓名、手机号、邮箱列。
-- ============================================================

CREATE DATABASE IF NOT EXISTS qihang
    DEFAULT CHARACTER SET utf8mb4
    DEFAULT COLLATE utf8mb4_unicode_ci;

USE qihang;

-- -----------------------------------------------------------
-- 7.1 企业（JWT 的 enterprise_id 即本表主键 编号）
-- -----------------------------------------------------------
CREATE TABLE IF NOT EXISTS `企业` (
    `编号`              BIGINT        NOT NULL AUTO_INCREMENT,
    `租户编号`          BIGINT        NOT NULL
                        COMMENT '企业租户；一租户一企业主体',
    `企业名称`          VARCHAR(200)  NOT NULL,
    `统一社会信用代码`  CHAR(18)      NULL
                        COMMENT '未知不编造，留 NULL',
    `账号`              VARCHAR(40)   NOT NULL,
    `口令摘要`          VARCHAR(255)  NOT NULL
                        COMMENT '只存口令摘要，明文口令不入库不入日志',
    `状态`              ENUM('active','disabled') NOT NULL DEFAULT 'active',
    `创建时间`          DATETIME      NOT NULL DEFAULT CURRENT_TIMESTAMP,
    `更新时间`          DATETIME      NOT NULL DEFAULT CURRENT_TIMESTAMP
                                      ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (`编号`),
    UNIQUE KEY uk_enterprise_tenant (`租户编号`),
    UNIQUE KEY uk_enterprise_account (`账号`),
    UNIQUE KEY uk_enterprise_credit (`统一社会信用代码`),
    UNIQUE KEY uk_enterprise_id_tenant (`编号`, `租户编号`),
    CONSTRAINT fk_enterprise_tenant FOREIGN KEY (`租户编号`) REFERENCES `租户`(`编号`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
  COMMENT='企业（B2B 企业主体：登录、岗位归属、授权的被授权方）';

-- -----------------------------------------------------------
-- 7.2 企业岗位（企业私有岗位；不复用爬虫表 岗位 / 招聘岗位，
--     后者缺企业所有权与发布生命周期，不混入企业私有岗位）
-- -----------------------------------------------------------
CREATE TABLE IF NOT EXISTS `企业岗位` (
    `编号`      BIGINT        NOT NULL AUTO_INCREMENT,
    `租户编号`  BIGINT        NOT NULL COMMENT '来自 JWT，禁止取自请求参数',
    `企业编号`  BIGINT        NOT NULL COMMENT '来自 JWT，禁止取自请求参数',
    `岗位名称`  VARCHAR(200)  NOT NULL,
    `JD原文`    TEXT          NOT NULL COMMENT '企业商业信息，日志默认不记录',
    `解析结果`  JSON          NOT NULL COMMENT 'engine 解析结构化结果原样保存',
    `引擎版本`  VARCHAR(64)   NOT NULL COMMENT '产生本行解析结果的引擎版本',
    `状态`      ENUM('open','closed') NOT NULL DEFAULT 'open',
    `创建时间`  DATETIME      NOT NULL DEFAULT CURRENT_TIMESTAMP,
    `更新时间`  DATETIME      NOT NULL DEFAULT CURRENT_TIMESTAMP
                              ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (`编号`),
    UNIQUE KEY uk_job_id_tenant (`编号`, `租户编号`),
    KEY idx_job_tenant_status (`租户编号`, `状态`, `编号`),
    KEY idx_job_enterprise (`企业编号`, `租户编号`),
    CONSTRAINT fk_job_enterprise_tenant FOREIGN KEY (`企业编号`, `租户编号`)
        REFERENCES `企业`(`编号`, `租户编号`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
  COMMENT='企业岗位（企业私有，解析结果由 engine 产出）';

-- -----------------------------------------------------------
-- 7.3 候选人授权（企业候选人池的唯一来源；由学校侧发起/确认）
--     有效授权 = 状态='active' 且（到期时间 IS NULL OR 到期时间 > 当前时间）。
--     过期不自动改写状态，查询按时间条件判定（见文末示例）。
--     查询必须 JOIN 学生并同时校验学生归属（文末 SQL 示例）。
-- -----------------------------------------------------------
CREATE TABLE IF NOT EXISTS `候选人授权` (
    `编号`          BIGINT        NOT NULL AUTO_INCREMENT,
    `候选人键`      CHAR(32)      NOT NULL
                    COMMENT '不透明令牌：secrets.token_hex(16)，不含学号，不可反推',
    `企业租户编号`  BIGINT        NOT NULL COMMENT '被授权的企业租户',
    `学校租户编号`  BIGINT        NOT NULL COMMENT '学生归属学校租户',
    `学生编号`      BIGINT        NOT NULL COMMENT '学生主键；永不直接返回企业',
    `授权级别`      ENUM('profile','contact') NOT NULL DEFAULT 'profile',
    `状态`          ENUM('active','revoked','expired') NOT NULL DEFAULT 'active',
    `授权时间`      DATETIME      NOT NULL COMMENT '后端写入',
    `到期时间`      DATETIME      NULL COMMENT 'NULL=长期有效',
    `撤销时间`      DATETIME      NULL COMMENT '撤销时后端回写',
    PRIMARY KEY (`编号`),
    UNIQUE KEY uk_candidate_key (`候选人键`),
    UNIQUE KEY uk_candidate_grant (`企业租户编号`, `学生编号`),
    UNIQUE KEY uk_grant_id_school (`编号`, `学校租户编号`),
    KEY idx_grant_enterprise (`企业租户编号`, `状态`, `授权级别`),
    KEY idx_grant_school_student (`学校租户编号`, `学生编号`),
    CONSTRAINT fk_grant_ent_tenant FOREIGN KEY (`企业租户编号`) REFERENCES `租户`(`编号`),
    CONSTRAINT fk_grant_sch_tenant FOREIGN KEY (`学校租户编号`) REFERENCES `租户`(`编号`),
    CONSTRAINT fk_grant_student   FOREIGN KEY (`学生编号`)     REFERENCES `学生`(`编号`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
  COMMENT='候选人授权（企业可见候选人池的唯一来源，撤权/过期即出池）';

-- -----------------------------------------------------------
-- 7.4 候选人联系记录（企业联系请求内部待办；不外发短信/邮件/站内信）
--     重复请求依赖 uk_contact_job_candidate 数据库唯一键防重（409），
--     前端防连点只是体验措施，不是一致性边界。
-- -----------------------------------------------------------
CREATE TABLE IF NOT EXISTS `候选人联系记录` (
    `编号`              BIGINT        NOT NULL AUTO_INCREMENT,
    `企业租户编号`      BIGINT        NOT NULL COMMENT '来自 JWT',
    `学校租户编号`      BIGINT        NOT NULL COMMENT '取自授权记录',
    `企业岗位编号`      BIGINT        NOT NULL,
    `候选人授权编号`    BIGINT        NOT NULL,
    `留言`              VARCHAR(500)  NOT NULL COMMENT '企业联系说明，1–500 字',
    `状态`              ENUM('requested','accepted','rejected','cancelled')
                        NOT NULL DEFAULT 'requested'
                        COMMENT 'requested 仅表示内部请求已创建，不表示对方同意',
    `创建时间`          DATETIME      NOT NULL DEFAULT CURRENT_TIMESTAMP,
    `处理时间`          DATETIME      NULL,
    PRIMARY KEY (`编号`),
    UNIQUE KEY uk_contact_job_candidate (`企业岗位编号`, `候选人授权编号`),
    KEY idx_contact_school (`学校租户编号`, `状态`, `创建时间`),
    KEY idx_contact_ent_tenant (`企业租户编号`, `状态`, `创建时间`),
    CONSTRAINT fk_contact_job_tenant FOREIGN KEY (`企业岗位编号`, `企业租户编号`)
        REFERENCES `企业岗位`(`编号`, `租户编号`),
    CONSTRAINT fk_contact_grant_school FOREIGN KEY (`候选人授权编号`, `学校租户编号`)
        REFERENCES `候选人授权`(`编号`, `学校租户编号`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
  COMMENT='候选人联系记录（内部待办，不含任何联系方式明文）';

-- ============================================================
-- 有效授权查询示例（契约 §7.3 口径；后端候选人池入口按此实现，
-- 全部参数来自 JWT，不来自请求体/URL/对话文本）
-- ============================================================
-- SELECT  g.`编号`         AS grant_id,
--         g.`候选人键`     AS candidate_key,
--         g.`授权级别`     AS grant_level,
--         g.`学校租户编号` AS school_tenant_id,
--         s.`编号`         AS student_ref    -- 仅内部使用，永不返回企业
-- FROM    `候选人授权` g
-- JOIN    `学生` s
--         ON  s.`编号`     = g.`学生编号`     -- 学生归属绑定①
--         AND s.`租户编号` = g.`学校租户编号` -- 学生归属绑定②
-- WHERE   g.`企业租户编号` = %s               -- JWT tenant_id
--   AND   g.`状态` = 'active'
--   AND  (g.`到期时间` IS NULL OR g.`到期时间` > NOW())
-- ORDER BY g.`编号`;
--
-- 撤销立即出池：UPDATE 状态='revoked' 且 撤销时间=NOW() 后，上述查询不再命中；
-- 过期自动出池：到期时间 <= NOW() 即不再命中，无需改状态。
-- 后续画像读取必须再带 s.`租户编号` = 学校租户编号 的条件
-- （先授权过滤，再读画像，顺序不得调换，契约 §3）。
--
-- 授权写入模板（勿在业务库手工执行；测试数据由测试交付在测试库准备，
-- 且 候选人键 必须由后端安全随机生成，禁止用学号派生）：
-- INSERT INTO `候选人授权`
--     (`候选人键`, `企业租户编号`, `学校租户编号`, `学生编号`,
--      `授权级别`, `状态`, `授权时间`, `到期时间`)
-- VALUES (%s, %s, %s, %s, 'profile', 'active', NOW(), %s);
