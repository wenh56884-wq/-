<template>
  <div ref="pageRoot" class="page bento-page">
    <FreshmanGuide
      :open="freshmanGuideOpen"
      :grade="guide.grade || '大一'"
      @complete="finishFreshmanGuide(true)"
      @skip="finishFreshmanGuide(false)"
    />

    <div class="bento-grid">
      <!-- 1. 启航结论 Hero -->
      <RouteHero
        class="bento-span-4 qh-reveal qh-hero"
        :style="{ '--qh-index': 0 }"
        tone="student"
        :eyebrow="`本学期结论 · ${warning.term || term || '-'}`"
        :title="heroConclusion"
        desc="整合学业预警、四年生涯航线与岗位推荐；所有数值由确定性引擎实算并经 Critic 回查。"
        :stats="[
          { label: '预警等级', value: levelText(warning.level), tone: levelTone },
          { label: '风险分', value: warning.risk_score ?? '—' },
          { label: '匹配岗位', value: items.length, suffix: '个', tone: 'good' }
        ]"
      >
        <template #actions>
          <el-button type="primary" @click="goJobs">浏览全部岗位</el-button>
          <el-button @click="goWarning">查看风险归因</el-button>
          <el-button @click="askAI('我这学期的学业预警情况怎么样？')">问启航智能体</el-button>
        </template>
      </RouteHero>

      <!-- 2. 遥测状态条（合并信任声明 + 数据刷新 + 竞赛通知角标） -->
      <div class="telemetry-strip bento-span-4 qh-reveal" :style="{ '--qh-index': 1 }">
        <div class="telemetry-left">
          <span class="verified-pill">
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M9 12l2 2 4-4M12 3l7 3v6c0 4.5-3 7.8-7 9-4-1.2-7-4.5-7-9V6l7-3z" /></svg>
            确定性引擎实算 · 未校验不展示
          </span>
          <span class="telemetry-age">数据更新于 {{ clock.ago(lastLoadAt) }}</span>
        </div>

        <div class="telemetry-right">
          <el-switch v-model="autoRefresh" size="small" active-text="30s 自动同步" />
          <el-button size="small" :loading="warningLoading || recLoading" @click="reloadAll">刷新</el-button>
          <button
            class="bell-btn"
            type="button"
            :class="{ 'has-new': unreadCnt > 0 }"
            :title="unreadCnt ? `${unreadCnt} 条新竞赛通知` : '暂无新竞赛通知'"
            @click="openNotices"
          >
            <svg viewBox="0 0 24 24" class="bell-icon" aria-hidden="true">
              <path d="M12 4a5 5 0 0 0-5 5v3l-1.5 2.5h13L17 12V9a5 5 0 0 0-5-5z" />
              <path d="M10 17.5a2 2 0 0 0 4 0" />
            </svg>
            <span>竞赛通知</span>
            <span v-if="unreadCnt" class="bell-badge">{{ unreadCnt > 99 ? '99+' : unreadCnt }}</span>
          </button>
        </div>
      </div>

      <!-- 3. 核心左翼：四年生涯规划 + 本周行动 + 选课联动 -->
      <el-card
        ref="guideCard"
        v-loading="guideLoading"
        shadow="never"
        class="guide-card bento-span-2 qh-reveal"
        :style="{ '--qh-index': 2 }"
      >
        <template #header>
          <div class="guide-head">
            <div>
              <p class="bento-eyebrow">CAREER COMPASS</p>
              <span class="card-title" style="margin: 0">生涯规划与本周行动</span>
            </div>
            <div class="guide-tags">
              <el-tag size="small" effect="plain">{{ guide.grade || '年级未知' }}</el-tag>
              <el-tag v-if="guide.intent" size="small" type="success" effect="dark">{{ guide.intent }}</el-tag>
              <el-tag v-if="guide.needs_intent" size="small" type="warning" effect="dark">待选方向</el-tag>
            </div>
          </div>
        </template>

        <!-- 新生引导 -->
        <template v-if="guide.needs_intent">
          <div class="onboard">
            <div class="onboard-head">
              <span class="onboard-badge">新生引导 · 第一步</span>
              <h3 class="onboard-title">选定毕业方向，生成你的四年规划航线</h3>
              <p class="onboard-sub">
                你当前是{{ guide.grade || '大一' }}，选定方向后，系统将按方向生成四年阶段路径、推荐岗位与竞赛清单。
              </p>
            </div>

            <div class="onboard-pick">
              <button
                v-for="opt in guide.options || []"
                :key="opt.value"
                type="button"
                class="pick-card"
                :class="{ 'is-on': selectedIntent === opt.value }"
                :aria-pressed="selectedIntent === opt.value"
                @click="selectedIntent = opt.value"
              >
                <span class="pick-name">{{ opt.label }}</span>
                <span class="pick-desc">{{ opt.desc }}</span>
              </button>
            </div>

            <div class="onboard-foot">
              <el-button type="primary" :loading="intentSaving" :disabled="!selectedIntent" @click="saveIntent">
                保存方向并生成规划
              </el-button>
              <span class="onboard-hint">
                {{ selectedIntentDesc || '选择一个毕业方向查看详情' }}
              </span>
            </div>
          </div>
        </template>

        <!-- 已有方向：四年航线 + 行动清单 -->
        <template v-else>
          <div class="guide-headline">{{ guide.headline }}</div>
          <div class="guide-meta">
            <span>目标方向：<b>{{ guide.direction?.name || '待探索' }}</b></span>
            <span class="muted">（{{ directionSourceText }}）</span>
            <el-button link type="primary" @click="showIntentPicker = !showIntentPicker">
              {{ showIntentPicker ? '收起调整' : '调整方向' }}
            </el-button>
          </div>

          <div v-if="showIntentPicker" class="intent-row">
            <el-radio-group v-model="selectedIntent" size="small">
              <el-radio-button v-for="opt in guide.options || []" :key="opt.value" :value="opt.value">
                {{ opt.label }}
              </el-radio-button>
            </el-radio-group>
            <el-button type="primary" size="small" :loading="intentSaving" :disabled="!selectedIntent" @click="saveIntent">
              保存
            </el-button>
          </div>

          <CareerRoute
            :all-steps="guide.all_steps || []"
            :steps="guide.steps || []"
            :stage="guide.stage || 'unknown'"
            :grade="guide.grade || ''"
            :direction="guide.direction?.name || ''"
          />

          <div v-if="weekActions.length" class="week-box">
            <div class="week-head">
              <span class="week-title">本周行动清单</span>
              <span class="week-sub">源自「{{ guide.steps[0]?.阶段 || '第一步' }}」</span>
            </div>
            <label v-for="(action, i) in weekActions" :key="i" class="week-item">
              <input type="checkbox" class="week-check" />
              <span class="week-text">{{ action }}</span>
            </label>
          </div>

          <div class="guide-cta">
            <router-link to="/student/academic" class="guide-cta-btn">
              去学业与成绩单 <span aria-hidden="true">↗</span>
            </router-link>
            <router-link to="/student/plan" class="guide-cta-btn">
              去报考竞争力分析 <span aria-hidden="true">↗</span>
            </router-link>
          </div>

          <div class="engine-line">
            规划引擎 {{ guide.engine_version || '-' }} · {{ guide.note }}
            <span v-if="guideTip" class="err">{{ guideTip }}</span>
          </div>
        </template>

        <!-- 选课联动 -->
        <div v-if="guide.elective" class="elective-link-box">
          <div class="elective-link-head">
            <span class="elective-link-title">选课联动 · 技能缺口</span>
            <el-tag
              v-if="guide.elective.window"
              size="small"
              :type="guide.elective.window.state === 'open' ? 'success' : (guide.elective.window.state === 'before' ? 'warning' : 'info')"
            >
              {{ guide.elective.window.state === 'open' ? '选课窗口开放中' : (guide.elective.window.state === 'before' ? '选课窗口未开放' : '选课窗口已结束') }}
            </el-tag>
          </div>
          <template v-if="guide.elective.available">
            <div v-if="(guide.elective.recommendations || []).length" class="elective-chips">
              <span v-for="(rec, i) in guide.elective.recommendations" :key="rec.name" class="elective-chip">
                <span class="elective-idx">{{ i + 1 }}</span>
                {{ rec.name }} · {{ rec.credit }}学分 · 得分 {{ rec.score }}
              </span>
            </div>
            <div v-if="guide.elective.gened?.applicable && (guide.elective.gened?.uncovered || []).length" class="elective-gened">
              <span class="elective-gened-label">{{ guide.elective.gened.required_cohort }}级通识必修未覆盖：</span>
              <el-tag v-for="m in guide.elective.gened.uncovered" :key="m" type="danger" size="small">{{ m }}</el-tag>
            </div>
            <div v-if="guide.elective.credits" class="elective-credits">
              毕业最低 {{ guide.elective.credits.total_required }} 学分 · 已修 {{ guide.elective.credits.earned }} · 已选 {{ guide.elective.credits.elected }} · 剩余 {{ guide.elective.credits.remaining }}
            </div>
            <div class="elective-link-cta">
              <router-link to="/student/academic?tab=elective" class="guide-cta-btn">
                智能体规划选课 <span aria-hidden="true">↗</span>
              </router-link>
              <a
                v-if="guide.elective.entry?.url"
                :href="guide.elective.entry.url"
                target="_blank"
                rel="noopener"
                class="elective-entry-link"
              >教务系统选课入口 ↗</a>
            </div>
          </template>
          <div v-else class="elective-note">{{ guide.elective.note }}</div>
        </div>
      </el-card>

      <!-- 4. 核心右翼：个人数字孪生 + 学业预警归因（合并消除重复） -->
      <section
        ref="warningCard"
        v-loading="warningLoading"
        class="bento-card bento-span-2 twin-dossier qh-reveal"
        :style="{ '--qh-index': 3 }"
        aria-labelledby="twin-title"
      >
        <!-- 深墨孪生星仪头部 -->
        <div class="twin-banner">
          <div class="twin-sphere-wrap" aria-hidden="true">
            <svg class="twin-sphere" viewBox="0 0 180 150" role="presentation">
              <defs>
                <radialGradient id="twinGlow" cx="50%" cy="48%" r="54%">
                  <stop offset="0" stop-color="#67e8f9" stop-opacity=".5" />
                  <stop offset=".48" stop-color="#2563eb" stop-opacity=".28" />
                  <stop offset="1" stop-color="#0f172a" stop-opacity="0" />
                </radialGradient>
                <radialGradient id="twinCoreFill" cx="38%" cy="32%" r="72%">
                  <stop offset="0" stop-color="#ffffff" />
                  <stop offset=".5" stop-color="#bae6fd" />
                  <stop offset="1" stop-color="#3b82f6" />
                </radialGradient>
                <path id="twinOrbC" d="M 32 75 a 58 58 0 1 0 116 0 a 58 58 0 1 0 -116 0" fill="none" />
              </defs>
              <circle cx="90" cy="75" r="70" fill="url(#twinGlow)" />
              <g class="twin-halo">
                <circle cx="90" cy="75" r="64" fill="none" stroke="#60a5fa" stroke-opacity=".45" stroke-dasharray="2 8" />
                <circle cx="90" cy="75" r="70" fill="none" stroke="#2dd4bf" stroke-opacity=".18" />
              </g>
              <g class="twin-ring ring-a">
                <ellipse cx="90" cy="75" rx="56" ry="18" fill="none" stroke="#7dd3fc" stroke-opacity=".7" stroke-width="1.2" />
              </g>
              <g class="twin-ring ring-b">
                <ellipse cx="90" cy="75" rx="40" ry="34" fill="none" stroke="#2dd4bf" stroke-opacity=".55" stroke-width="1.1" />
              </g>
              <circle cx="90" cy="75" r="17" fill="url(#twinCoreFill)" fill-opacity=".9" />
              <circle cx="90" cy="75" r="4.5" fill="#ffffff" />
              <g class="twin-chip">
                <animateMotion dur="22s" repeatCount="indefinite"><mpath href="#twinOrbC" /></animateMotion>
                <rect x="-15" y="-9" width="30" height="18" rx="9" fill="rgba(15,23,42,.92)" stroke="#7dd3fc" stroke-width=".9" />
                <text y="3.5" text-anchor="middle" fill="#e0f2fe" font-size="9">学业</text>
              </g>
              <g class="twin-chip">
                <animateMotion dur="22s" begin="-11s" repeatCount="indefinite"><mpath href="#twinOrbC" /></animateMotion>
                <rect x="-15" y="-9" width="30" height="18" rx="9" fill="rgba(15,23,42,.92)" stroke="#2dd4bf" stroke-width=".9" />
                <text y="3.5" text-anchor="middle" fill="#ccfbf1" font-size="9">生涯</text>
              </g>
            </svg>
          </div>

          <div class="twin-meta">
            <div class="twin-eyebrow-row">
              <span class="twin-eyebrow">PERSONAL DIGITAL TWIN</span>
              <span class="twin-live"><i /> {{ warningLoading || recLoading ? '同步中' : '在线镜像' }}</span>
            </div>
            <h2 id="twin-title" class="twin-name">{{ warning.name || '学生' }} <small>{{ warning.student_no || '-' }}</small></h2>
            <p class="twin-sub">重庆财经学院 · 学期 {{ warning.term || term || '-' }} · 可用指标 {{ warning.coverage ?? '-' }} 项</p>
            <div class="twin-banner-actions">
              <el-button
                size="small"
                class="twin-ask-btn"
                @click="askAI('请基于我的数字孪生画像中已同步的学业状态、生涯方向和岗位推荐，帮我解读当前情况，并给出下一步建议；缺失的信息请明确说明，不要推测。')"
              >
                让智能体解读我的画像 ↗
              </el-button>
            </div>
          </div>
        </div>

        <!-- 风险状态与归因 -->
        <div class="dossier-section">
          <div class="dossier-head">
            <span class="dossier-label">学业风险与归因</span>
            <div class="dossier-badges">
              <el-tag :type="levelType(warning.level)" effect="dark" size="small">
                {{ levelText(warning.level) }}
              </el-tag>
              <span class="risk-pill">
                风险分 <b><count-number :value="warning.risk_score" /></b>
              </span>
            </div>
          </div>

          <div v-if="warning.missing?.length" class="missing-tip">
            缺失指标：{{ warning.missing.join('、') }}
          </div>

          <div v-if="warningLoading === false && !(warning.reasons || []).length" class="reason-ok">
            <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9" /><path d="M8.5 12.5l2.5 2.5 4.5-4.5" /></svg>
            本学期暂无触发预警项，继续保持当前学习节奏
          </div>
          <div v-else class="reason-line">
            <span v-for="(item, index) in warning.reasons || []" :key="index" class="reason-chip">
              {{ item }}
            </span>
          </div>
        </div>

        <!-- 4项本人核心指标 -->
        <div class="dossier-section">
          <div class="dossier-head">
            <span class="dossier-label">本人核心指标</span>
            <router-link to="/student/campus" class="dossier-link">五域校园洞察 →</router-link>
          </div>
          <div class="metric-tiles">
            <div class="metric-tile">
              <span>均分 / GPA</span>
              <b>{{ metric('gpa') }}</b>
            </div>
            <div class="metric-tile">
              <span>成绩变化</span>
              <b>{{ metric('gpa_drop') }}</b>
            </div>
            <div class="metric-tile">
              <span>课堂出勤率</span>
              <b>{{ metricRate('attendance_rate') }}</b>
            </div>
            <div class="metric-tile">
              <span>班级排名百分位</span>
              <b>{{ metric('class_rank_pct') }}</b>
            </div>
          </div>
        </div>

        <div class="engine-line">
          预警引擎 {{ warning.engine_version || '-' }} · 画像版本 {{ warning.calc_version || '-' }}
          <span v-if="warningTip" class="err">{{ warningTip }}</span>
        </div>
      </section>

      <!-- 5. 岗位推荐（合并为一处完整高质量展区） -->
      <el-card shadow="never" class="rec-card bento-span-4 qh-reveal" :style="{ '--qh-index': 4 }">
        <template #header>
          <div class="rec-head">
            <div class="rec-head-title">
              <p class="bento-eyebrow">HYBRID RECOMMENDATION</p>
              <span class="card-title" style="margin: 0">为你匹配的岗位</span>
              <span class="rec-sub">点击任意岗位卡片，查看多维打分、三段式理由与建议参加的竞赛</span>
            </div>
            <div class="rec-controls">
              <span class="rec-topn-label">展示数量</span>
              <el-input-number v-model="topN" :min="1" :max="20" size="small" />
              <el-button type="primary" size="small" :loading="recLoading" @click="loadRecommendations">
                刷新推荐
              </el-button>
              <el-button size="small" @click="goJobs">全部岗位库 ↗</el-button>
            </div>
          </div>
        </template>

        <StatePanel
          v-if="!recLoading && !items.length"
          variant="empty"
          compact
          :title="recTip || '暂无推荐结果'"
          desc="只展示确定性引擎实算并返回的推荐结果，系统不会用示例岗位占位。"
          retryable
          retry-text="重新匹配"
          @retry="loadRecommendations"
        />

        <div v-else v-loading="recLoading" class="rec-grid">
          <div
            v-for="(item, index) in items"
            :key="item.job_id"
            class="rec-cell"
            role="button"
            tabindex="0"
            @click="openDetail(item)"
            @keyup.enter="openDetail(item)"
          >
            <div class="cell-top">
              <span class="cell-rank">{{ String(index + 1).padStart(2, '0') }}</span>
              <div class="cell-score-wrap" :title="`匹配度 ${fmtScore(item.final_score)}`">
                <span class="cell-score-label">匹配分</span>
                <strong class="cell-score qh-tech-gradient-text">{{ fmtScore(item.final_score) }}</strong>
              </div>
            </div>

            <div class="cell-title" :title="item.title">{{ item.title }}</div>
            <div class="cell-meta" :title="`${item.company || ''} · ${item.city || '城市不限'}`">
              {{ item.company || '企业未标注' }} · {{ item.city || '城市不限' }}
            </div>

            <div class="cell-salary-row">
              <span class="cell-salary">{{ salaryText(item) }} 元/月</span>
              <span v-if="item.direction" class="cell-dir">{{ item.direction }}</span>
            </div>

            <div class="cell-tags">
              <span v-for="(t, i) in (item.hit_items || []).slice(0, 2)" :key="'h' + i" class="mini-tag hit">
                ✓ {{ t }}
              </span>
              <span v-for="(t, i) in (item.gap_items || []).slice(0, 1)" :key="'g' + i" class="mini-tag gap">
                △ {{ t }}
              </span>
              <span
                v-if="(item.hit_items || []).length + (item.gap_items || []).length > 3"
                class="mini-tag more"
                :title="[...(item.hit_items || []), ...(item.gap_items || [])].join('、')"
              >+{{ (item.hit_items || []).length + (item.gap_items || []).length - 3 }}</span>
            </div>

            <div class="cell-advice" :title="item.advice || ''">
              <span>建议：</span>{{ item.advice || '查看详情以了解完整行动清单' }}
            </div>

            <div class="cell-foot">
              <span v-if="item.peer_count" class="cell-peer">
                同段位 {{ item.peer_count }} 人关注 · 协同 {{ item.cf_score }}
              </span>
              <span class="cell-detail-link">查看详情 ↗</span>
            </div>
          </div>
        </div>

        <div class="engine-line">
          推荐引擎 {{ recs.recommend_version || recs.engine_version || '-' }} · 候选池 {{ recs.candidate_cnt ?? '-' }} 条
          <span v-if="recs.note" class="err">{{ recs.note }}</span>
        </div>
      </el-card>

      <!-- 6. 流程申请 -->
      <el-card
        v-if="wfRuns.length || wfAvailable.length"
        shadow="never"
        class="wf-card bento-span-4 qh-reveal"
        :style="{ '--qh-index': 5 }"
      >
        <template #header>
          <div class="wf-head">
            <span class="card-title" style="margin: 0">流程申请</span>
            <span class="wf-hint">提交后需教师审批，通过后才以你的本人身份取数执行</span>
          </div>
        </template>
        <div v-if="wfRuns.length" class="wf-list">
          <div v-for="r in wfRuns" :key="r.id" class="wf-item">
            <div class="wf-item-main">
              <span class="wf-name">{{ r.name }}</span>
              <el-tag :type="wfTone(r.status)" size="small">{{ r.status_text }}</el-tag>
              <span v-if="r.error" class="wf-err" :title="r.error">{{ r.error }}</span>
            </div>
            <div class="wf-item-sub">
              <span>提交于 {{ fmtTs(r.submitted_at) }}</span>
              <span v-if="r.steps?.length">执行：{{ r.steps.map(x => x.title).join(' → ') }}</span>
              <span v-if="r.decided?.action === 'reject'" class="wf-reject">
                教师意见：{{ r.decided.comment || '（未填写）' }}
              </span>
              <span v-else-if="r.decided?.action === 'approve' && r.decided.comment" class="wf-ok">
                教师意见：{{ r.decided.comment }}
              </span>
            </div>
          </div>
        </div>

        <div v-if="wfAvailable.length" class="wf-apply" :class="{ 'has-runs': wfRuns.length }">
          <span class="wf-apply-label">可发起的审批流程</span>
          <button
            v-for="w in wfAvailable"
            :key="w.id"
            type="button"
            class="wf-chip"
            :title="w.description || ''"
            @click="applyWorkflow(w)"
          >
            <b>{{ w.name }}</b>
            <span v-if="w.description" class="wf-chip-desc">{{ w.description }}</span>
          </button>
        </div>
      </el-card>

      <!-- 7. 常用模块直达条 -->
      <section class="bento-card bento-span-4 quick-card qh-reveal" :style="{ '--qh-index': 6 }">
        <div class="quick-head">
          <span class="card-title" style="margin: 0">工作区直达</span>
          <span class="bento-eyebrow" style="margin: 0">QUICK LAUNCHER</span>
        </div>
        <div class="quick-grid">
          <router-link v-for="q in quickLinks" :key="q.to" :to="q.to" class="quick-item">
            <span class="bento-icon qh-icon" aria-hidden="true">
              <svg viewBox="0 0 24 24"><path :d="q.icon" /></svg>
            </span>
            <div class="quick-copy">
              <span class="quick-name">{{ q.name }}</span>
              <span class="quick-desc">{{ q.desc }}</span>
            </div>
            <span class="qh-arrow" aria-hidden="true">↗</span>
          </router-link>
        </div>
      </section>
    </div>

    <!-- 岗位详情抽屉 -->
    <el-drawer v-model="detailOpen" :size="drawerSize" direction="rtl" :with-header="false">
      <div v-if="active" class="detail-shell drawer-panel">
        <header class="detail-head">
          <div class="detail-head-text">
            <span class="detail-eyebrow">推荐岗位详情</span>
            <div class="detail-title" :title="active.title">{{ active.title }}</div>
            <div class="detail-sub">{{ active.company || '公司未填' }} · {{ active.city || '城市不限' }}</div>
          </div>
          <button class="icon-btn" type="button" aria-label="关闭详情" @click="detailOpen = false">
            <svg viewBox="0 0 24 24" class="ico"><path d="M6 6l12 12M18 6L6 18" /></svg>
          </button>
        </header>

        <div class="detail-body">
          <div class="detail-kpis">
            <div class="kpi is-accent">
              <div class="kpi-label">综合匹配</div>
              <div class="kpi-value">{{ fmtScore(active.final_score) }}</div>
            </div>
            <div class="kpi">
              <div class="kpi-label">薪资区间</div>
              <div class="kpi-value small">{{ salaryText(active) }} 元/月</div>
            </div>
            <div class="kpi">
              <div class="kpi-label">成绩门槛</div>
              <div class="kpi-value small">{{ active.min_gpa ?? '-' }} 分</div>
            </div>
            <div class="kpi">
              <div class="kpi-label">同伴热度</div>
              <div class="kpi-value small">{{ active.peer_count ?? '—' }} 人</div>
            </div>
            <div class="kpi">
              <div class="kpi-label">岗位方向</div>
              <div class="kpi-value small">{{ active.direction || '-' }}</div>
            </div>
          </div>

          <div class="sec-title">{{ dimTitle }}</div>
          <div class="dim-list">
            <div v-for="(value, key) in active.dims || {}" :key="key" class="dim-row">
              <span class="dim-name">{{ DIM_TEXT[key] || key }}</span>
              <span class="dim-bar"><i :style="{ width: `${Math.round(Number(value || 0) * 100)}%` }" /></span>
              <span class="dim-value">{{ fmtScore(value) }}</span>
            </div>
          </div>

          <div v-if="active.reasons" class="sec-title">三段式理由（内容 / 课程链 / 同伴证据）</div>
          <div v-if="active.reasons" class="reason-block">
            <div class="reason-row"><span class="rk">内容匹配</span><span>{{ active.reasons.knowledge }}</span></div>
            <div class="reason-row"><span class="rk">课程链</span><span>{{ active.reasons.skill }}</span></div>
            <div class="reason-row"><span class="rk">同伴证据</span><span>{{ active.reasons.potential }}</span></div>
            <div v-if="active.cf_score != null" class="reason-row">
              <span class="rk">协同权重</span><span>{{ active.cf_score }}（召回B，0.7×内容 + 0.3×协同）</span>
            </div>
          </div>

          <div class="sec-title">为什么推荐给你</div>
          <ul class="ul-hit">
            <li v-for="(t, i) in active.hit_items || []" :key="'h' + i">{{ t }}</li>
            <li v-if="!(active.hit_items || []).length">暂无可归因的命中项</li>
          </ul>

          <div class="sec-title">还差什么</div>
          <ul class="ul-gap">
            <li v-for="(t, i) in active.gap_items || []" :key="'g' + i">{{ t }}</li>
            <li v-if="!(active.gap_items || []).length">当前没有检测到明显缺口</li>
          </ul>

          <div class="sec-title">需要做的</div>
          <ol class="ol-action">
            <li v-for="(t, i) in active.action_items || []" :key="'a' + i">{{ t }}</li>
            <li v-if="!(active.action_items || []).length">{{ active.advice || '保持当前节奏即可' }}</li>
          </ol>

          <div class="sec-title comp-sec-head">
            <span>该参加的比赛</span>
            <el-radio-group v-model="track" size="small" class="track-switch" @change="loadCompetitions">
              <el-radio-button value="就业">就业</el-radio-button>
              <el-radio-button value="考公">考公</el-radio-button>
            </el-radio-group>
          </div>
          <div v-if="compLoading" class="comp-loading">正在按你的方向筛选官方竞赛…</div>
          <div v-else-if="!(competitions.length)" class="comp-loading">暂无匹配的竞赛</div>
          <div v-else class="comp-list">
            <div v-for="c in competitions" :key="c.competition_id" class="comp-cell">
              <div class="comp-top">
                <span class="comp-cat" :class="'cat-' + String(c.category || '').toLowerCase()">
                  {{ c.category }} 类
                </span>
                <span class="comp-name" :title="c.name">{{ c.name }}</span>
              </div>
              <div class="comp-org">{{ c.org_unit }}</div>
              <div class="comp-why">{{ c.match_reason }}</div>
              <div v-if="c.reward" class="comp-reward">认定/奖励：{{ c.reward }}</div>
              <a class="comp-link" :href="c.source_url" target="_blank" rel="noopener">
                查看官方通知 →
              </a>
            </div>
          </div>
          <div class="engine-line">
            竞赛库 {{ comps.engine_version || '-' }} · 候选 {{ comps.candidate_cnt ?? '-' }} 项 ·
            来源：重庆财经学院教务处
          </div>
        </div>
      </div>
    </el-drawer>
  </div>
</template>

<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ElMessage } from 'element-plus/es/components/message/index.mjs'
import { ElMessageBox } from 'element-plus/es/components/message-box/index.mjs'

import http from '../api/http'
import router from '../router'
import CareerRoute from '../components/career/CareerRoute.vue'
import StatePanel from '../components/common/StatePanel.vue'
import CountNumber from '../components/CountNumber.vue'
import FreshmanGuide, { guideStorageKey } from '../components/FreshmanGuide.vue'
import RouteHero from '../components/brand/RouteHero.vue'
import { useClock } from '../composables/useSystemStatus'
import { useReveal } from '../composables/useReveal'

const pageRoot = ref(null)
const { refresh } = useReveal(pageRoot)

function queueReveal() {
  nextTick(refresh)
}

const LEVEL_TEXT = { red: '红色预警', orange: '橙色预警', yellow: '黄色预警', none: '正常', unknown: '数据不足' }
const LEVEL_TYPE = { red: 'danger', orange: 'warning', yellow: 'warning', none: 'success', unknown: 'info' }

const autoRefresh = ref(false)
const lastLoadAt = ref(null)
let timer = null
const clock = useClock()

const term = ref('2025-2026-2')
const topN = ref(5)
const guideLoading = ref(false)
const guideTip = ref('')
const intentSaving = ref(false)
const guide = ref({})
const selectedIntent = ref('')
const showIntentPicker = ref(false)
const freshmanGuideOpen = ref(false)
const guideCard = ref(null)
const warningLoading = ref(false)
const recLoading = ref(false)
const warningTip = ref('')
const recTip = ref('')
const warning = ref({})
const recs = ref({})
const items = ref([])

const QUICK_LINKS = [
  {
    to: '/student/academic',
    name: '成绩单',
    desc: '每学年课程成绩',
    icon: 'M7 3h7l4 4v14H7a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2zM14 3v4h4M9 13h6M9 17h4'
  },
  {
    to: '/student/academic?tab=forecast',
    name: '学业预测',
    desc: '下学期绩点与风险',
    icon: 'M4 18V9M10 18V5M16 18v-6M2 18h20'
  },
  {
    to: '/student/interview',
    name: '模拟面试',
    desc: '简历出题 · 逐题点评',
    icon: 'M12 3a3 3 0 0 1 3 3v5a3 3 0 0 1-6 0V6a3 3 0 0 1 3-3zM5 11a7 7 0 0 0 14 0M12 18v3'
  },
  {
    to: '/student/opportunity',
    name: '岗位库',
    desc: '按方向筛选岗位',
    icon: 'M3 8h18v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8zM9 8V6a2 2 0 0 1 2-2h2a2 2 0 0 1 2 2v2M3 13h18'
  },
  {
    to: '/student/opportunity?tab=exams',
    name: '招考信息',
    desc: '考公 / 考编 / 考研',
    icon: 'M12 4l9 4-9 4-9-4 9-4zM5 11v5c0 1.7 3.1 3 7 3s7-1.3 7-3v-5'
  },
  {
    to: '/student/kg',
    name: '知识图谱',
    desc: '专业—课程—岗位',
    icon: 'M6 8a2 2 0 1 0 0-4 2 2 0 0 0 0 4zM18 8a2 2 0 1 0 0-4 2 2 0 0 0 0 4zM12 20a2 2 0 1 0 0-4 2 2 0 0 0 0 4zM7.5 7.5l3 5M16.5 7.5l-3 5M8 9h8'
  }
]

const quickLinks = QUICK_LINKS
const warningCard = ref(null)

const heroConclusion = computed(() => {
  const info = warning.value || {}
  const who = info.name ? `${info.name}，` : ''
  const jobCnt = items.value.length
  if (!info.level) return '本学期预警数据还在计算，稍后可查看完整结论'
  if (info.level === 'none') {
    return `${who}本学期未触发预警项，已按你的画像匹配 ${jobCnt} 个岗位`
  }
  if (info.level === 'unknown') {
    return `${who}本学期可用指标不足，暂不判定等级；已按现有数据匹配 ${jobCnt} 个岗位`
  }
  const reasons = info.reasons || []
  const why = reasons.length ? `触发原因：${reasons.slice(0, 2).join('、')}` : '暂无触发项'
  return `${who}本学期为${levelText(info.level)}，${why}；已匹配 ${jobCnt} 个岗位，优先补齐下方缺口`
})

const levelTone = computed(() => {
  const level = warning.value?.level
  if (!level || level === 'unknown') return 'unknown'
  if (level === 'none' || level === 'normal' || level === 'green') return 'good'
  return level
})

const weekActions = computed(() => {
  const first = (guide.value?.steps || [])[0]
  return ((first?.行动) || []).slice(0, 3)
})

function goJobs() {
  router.push('/student/opportunity')
}

const wfRuns = ref([])
const wfAvailable = ref([])

function wfTone(status) {
  return { pending: 'warning', running: 'primary', success: 'success',
           failed: 'danger', rejected: 'info' }[status] || 'info'
}

function fmtTs(iso) {
  return iso ? String(iso).replace('T', ' ').slice(0, 16) : ''
}

async function loadWfRuns() {
  try {
    const { data } = await http.get('/workflow/my-runs', { params: { limit: 5 } })
    wfRuns.value = data?.items || []
    wfAvailable.value = data?.available || []
  } catch {
    wfRuns.value = []
    wfAvailable.value = []
  }
}

async function applyWorkflow(w) {
  try {
    await ElMessageBox.confirm(
      `「${w.name}」会提交给教师审批，通过后才执行，且只读取你自己的数据。`,
      '确认提交申请？',
      { type: 'info', confirmButtonText: '提交申请', cancelButtonText: '再看看' }
    )
  } catch {
    return
  }
  askAI(`帮我跑一遍${w.name}`)
}

function goWarning() {
  const node = warningCard.value?.$el || warningCard.value
  node?.scrollIntoView?.({ behavior: 'smooth', block: 'start' })
}

function askAI(question) {
  window.dispatchEvent(new CustomEvent('qh:ask-ai', { detail: { question } }))
}

const directionSourceText = computed(() => {
  const map = { 'profile.interest': '来自画像兴趣', intent: '由目标推导', none: '待补充' }
  return map[guide.value?.direction?.source] || '待补充'
})

const selectedIntentDesc = computed(() => {
  const opt = (guide.value?.options || []).find((item) => item.value === selectedIntent.value)
  return opt?.desc || ''
})

function levelText(level) {
  return LEVEL_TEXT[level] || level || '-'
}

function levelType(level) {
  return LEVEL_TYPE[level] || 'info'
}

function metric(key) {
  const value = warning.value?.metrics?.[key]
  return value === null || value === undefined ? '-' : value
}

function metricRate(key) {
  const value = warning.value?.metrics?.[key]
  return value === null || value === undefined ? '-' : `${(Number(value) * 100).toFixed(1)}%`
}

function fmtScore(score) {
  return score === null || score === undefined ? '-' : Number(score).toFixed(4)
}

function salaryText(item) {
  const min = item.salary_min
  const max = item.salary_max
  if (min === null || min === undefined || max === null || max === undefined) return '薪资面议'
  return `${Math.round(Number(min))}-${Math.round(Number(max))}`
}

const DIM_TEXT = {
  major_match: '专业匹配',
  gpa_gate: '成绩门槛',
  skill_cover: '技能覆盖',
  interest_fit: '兴趣方向',
  soft_skills: '职业素养',
  potential: '发展潜力'
}

const DIM_CN = ['零', '一', '二', '三', '四', '五', '六', '七']
const dimTitle = computed(() => {
  const n = Object.keys(active.value?.dims || {}).length || 4
  return `${DIM_CN[n] || n} 维打分`
})

const detailOpen = ref(false)
const active = ref(null)
const drawerSize = computed(() => (window.innerWidth < 768 ? '100%' : '500px'))
const track = ref('就业')
const compLoading = ref(false)
const comps = ref({})
const competitions = ref([])

async function openDetail(item) {
  active.value = item
  detailOpen.value = true
  await loadCompetitions()
}

async function loadCompetitions() {
  const item = active.value
  if (!item) return
  compLoading.value = true
  try {
    const { data } = await http.get('/student/competitions', {
      params: { track: track.value, direction: item.direction || '', job_title: item.title || '', limit: 6 }
    })
    comps.value = data || {}
    competitions.value = data?.items || []
  } catch (err) {
    comps.value = {}
    competitions.value = []
    ElMessage.error(err?.response?.data?.detail || '竞赛推荐加载失败')
  } finally {
    compLoading.value = false
  }
}

const unreadCnt = ref(0)
let noticeTimer = null

async function loadNoticeCount() {
  try {
    const { data } = await http.get('/student/notices', { params: { limit: 1 } })
    unreadCnt.value = Number(data?.unread_cnt || 0)
  } catch {
    unreadCnt.value = 0
  }
}

function openNotices() {
  window.dispatchEvent(new CustomEvent('qh:open-notices'))
}

async function loadGuide() {
  guideLoading.value = true
  guideTip.value = ''
  try {
    const { data } = await http.get('/career/guide', { params: { term: term.value } })
    guide.value = data || {}
    selectedIntent.value = data?.intent || ''
  } catch (err) {
    guide.value = {}
    guideTip.value = err?.response?.data?.detail || '生涯规划加载失败'
  } finally {
    guideLoading.value = false
    queueReveal()
  }
}

async function saveIntent() {
  const value = String(selectedIntent.value || '').trim()
  if (!value) {
    ElMessage.warning('请先选择目标')
    return
  }
  intentSaving.value = true
  try {
    await http.put('/career/intent', { intent: value })
    ElMessage.success(`已保存目标：${value}`)
    showIntentPicker.value = false
    await loadGuide()
  } catch (err) {
    const detail = err?.response?.data?.detail || '目标保存失败'
    ElMessage.error(detail)
    guideTip.value = detail
  } finally {
    intentSaving.value = false
  }
}

function freshmanGuideStorageKey() {
  return guideStorageKey('student')
}

function maybeOpenFreshmanGuide() {
  if (new URLSearchParams(window.location.search).get('tour') === '1') return
  const grade = String(guide.value?.grade || '')
  if (!grade.includes('大一')) return
  if (localStorage.getItem(freshmanGuideStorageKey()) === 'done') return
  freshmanGuideOpen.value = true
}

async function finishFreshmanGuide(scrollToDirection) {
  freshmanGuideOpen.value = false
  try {
    localStorage.setItem(freshmanGuideStorageKey(), 'done')
  } catch {
    /* ignore */
  }
  if (!scrollToDirection) return
  await nextTick()
  const node = guideCard.value?.$el || guideCard.value
  node?.scrollIntoView?.({ behavior: 'smooth', block: 'center' })
}

async function loadWarning() {
  warningLoading.value = true
  warningTip.value = ''
  try {
    const { data } = await http.get('/student/warning', { params: { term: term.value } })
    warning.value = data || {}
  } catch (err) {
    warning.value = {}
    warningTip.value = err?.response?.data?.detail || '预警数据加载失败'
  } finally {
    warningLoading.value = false
  }
}

async function loadRecommendations() {
  recLoading.value = true
  recTip.value = ''
  try {
    const { data } = await http.get('/student/recommendations', {
      params: { term: term.value, top_n: topN.value }
    })
    recs.value = data || {}
    items.value = data?.items || []
    if (!items.value.length) {
      recTip.value = data?.note || '本学期没有可用推荐（成绩或专业数据不足）'
    }
  } catch (err) {
    recs.value = {}
    items.value = []
    recTip.value = err?.response?.data?.detail || '推荐数据加载失败'
    ElMessage.error(recTip.value)
  } finally {
    recLoading.value = false
  }
}

async function reloadAll() {
  await Promise.all([loadWarning(), loadRecommendations()])
  lastLoadAt.value = new Date()
  queueReveal()
}

watch(autoRefresh, (on) => {
  if (timer) clearInterval(timer)
  timer = on ? setInterval(reloadAll, 30000) : null
})

onMounted(async () => {
  queueReveal()
  const guideTask = loadGuide().then(maybeOpenFreshmanGuide)
  const pageTask = Promise.all([reloadAll(), loadNoticeCount(), loadWfRuns()])
  await Promise.all([guideTask, pageTask])
  noticeTimer = setInterval(loadNoticeCount, 60000)
})

onBeforeUnmount(() => {
  if (timer) clearInterval(timer)
  if (noticeTimer) clearInterval(noticeTimer)
})
</script>

<style scoped>
/* ---------- 遥测状态条 ---------- */
.telemetry-strip {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  padding: 10px 16px;
  background: #ffffff;
  border: 1px solid var(--qh-border);
  border-radius: 14px;
  box-shadow: var(--qh-shadow-xs);
}

.telemetry-left,
.telemetry-right {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}

.verified-pill {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 4px 10px;
  border-radius: 999px;
  background: var(--qh-teal-soft);
  color: #0f766e;
  font-size: 12.5px;
  font-weight: 600;
}

.verified-pill svg {
  width: 14px;
  height: 14px;
  fill: none;
  stroke: currentColor;
  stroke-width: 2;
  stroke-linecap: round;
  stroke-linejoin: round;
}

.telemetry-age {
  font-size: 12.5px;
  color: var(--qh-text-mute);
}

.bell-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 6px 12px;
  border: 1px solid var(--qh-border);
  border-radius: 999px;
  background: #f8fafd;
  color: var(--qh-text-sub);
  font-family: inherit;
  font-size: 12.5px;
  font-weight: 600;
  cursor: pointer;
  transition: border-color 150ms ease, color 150ms ease, background-color 150ms ease;
}

.bell-btn:hover,
.bell-btn.has-new {
  border-color: #93c5fd;
  background: #eaf0ff;
  color: var(--qh-primary);
}

.bell-icon {
  width: 14px;
  height: 14px;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.8;
}

.bell-badge {
  padding: 1px 6px;
  border-radius: 999px;
  background: var(--qh-red);
  color: #fff;
  font-family: var(--cf-font-mono);
  font-size: 10.5px;
  font-weight: 700;
}

/* ---------- 生涯规划卡 ---------- */
.guide-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
}

.guide-tags {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}

.onboard-head {
  padding: 14px 16px;
  border-radius: 14px;
  background: linear-gradient(135deg, #f0f5ff 0%, #effaf8 100%);
  border: 1px solid #d5e3fb;
}

.onboard-badge {
  display: inline-block;
  padding: 2px 9px;
  border-radius: 999px;
  background: var(--qh-primary);
  color: #fff;
  font-size: 11px;
  font-weight: 650;
}

.onboard-title {
  margin: 8px 0 4px;
  font-size: 17px;
  font-weight: 700;
  color: var(--qh-text);
}

.onboard-sub {
  margin: 0;
  font-size: 13px;
  color: var(--qh-text-sub);
}

.onboard-pick {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
  margin-top: 14px;
}

.pick-card {
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 12px 14px;
  border: 1px solid var(--qh-border);
  border-radius: 12px;
  background: #ffffff;
  text-align: left;
  font-family: inherit;
  cursor: pointer;
  transition: border-color 160ms ease, background-color 160ms ease, box-shadow 160ms ease;
}

.pick-card:hover {
  border-color: #93c5fd;
}

.pick-card.is-on {
  border-color: var(--qh-primary);
  background: #f0f5ff;
  box-shadow: 0 0 0 3px rgba(25, 81, 195, 0.12);
}

.pick-name {
  font-size: 14.5px;
  font-weight: 650;
  color: var(--qh-text);
}

.pick-desc {
  font-size: 12px;
  color: var(--qh-text-sub);
  line-height: 1.5;
}

.onboard-foot {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
  margin-top: 14px;
}

.onboard-hint {
  font-size: 12.5px;
  color: var(--qh-text-mute);
}

.guide-headline {
  font-size: 15.5px;
  font-weight: 650;
  color: var(--qh-text);
  line-height: 1.5;
}

.guide-meta {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  margin-top: 6px;
  font-size: 13px;
  color: var(--qh-text-sub);
}

.intent-row {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  margin-top: 10px;
  padding: 10px 12px;
  border-radius: 10px;
  background: #f8fafd;
  border: 1px solid var(--qh-border);
}

.week-box {
  margin-top: 14px;
  padding: 12px 14px;
  border-radius: 12px;
  background: #f8fafd;
  border: 1px solid var(--qh-border);
}

.week-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 8px;
}

.week-title {
  font-size: 13.5px;
  font-weight: 650;
  color: var(--qh-text);
}

.week-sub {
  font-size: 11.5px;
  color: var(--qh-text-mute);
}

.week-item {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  padding: 4px 0;
  font-size: 13.5px;
  color: var(--qh-text-sub);
  cursor: pointer;
}

.week-check {
  margin-top: 4px;
  accent-color: var(--qh-primary);
}

.week-item:has(.week-check:checked) .week-text {
  text-decoration: line-through;
  color: var(--qh-text-mute);
}

.guide-cta,
.elective-link-cta {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  margin-top: 12px;
}

.guide-cta-btn {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 6px 12px;
  border-radius: 999px;
  border: 1px solid #cbd5e1;
  background: #ffffff;
  color: var(--qh-primary);
  font-size: 12.5px;
  font-weight: 600;
  text-decoration: none;
  transition: border-color 150ms ease, background-color 150ms ease;
}

.guide-cta-btn:hover {
  border-color: var(--qh-primary);
  background: #eaf0ff;
}

.elective-link-box {
  margin-top: 14px;
  padding: 12px 14px;
  border-radius: 12px;
  background: linear-gradient(135deg, #f8fafd 0%, #f0f9f8 100%);
  border: 1px solid #d5e6e4;
}

.elective-link-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 8px;
}

.elective-link-title {
  font-size: 13.5px;
  font-weight: 650;
  color: var(--qh-text);
}

.elective-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.elective-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 4px 10px;
  border-radius: 999px;
  background: #ffffff;
  border: 1px solid #cbd5e1;
  font-size: 12px;
  color: var(--qh-text);
}

.elective-idx {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 17px;
  height: 17px;
  border-radius: 50%;
  background: var(--qh-primary-soft);
  color: var(--qh-primary);
  font-family: var(--cf-font-mono);
  font-size: 10.5px;
  font-weight: 700;
}

.elective-gened,
.elective-credits,
.elective-note {
  margin-top: 8px;
  font-size: 12.5px;
  color: var(--qh-text-sub);
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
}

.elective-entry-link {
  font-size: 12.5px;
  font-weight: 600;
  color: var(--qh-teal);
  text-decoration: none;
}

/* ---------- 数字孪生与学业风险档案卡 ---------- */
.twin-dossier {
  display: flex;
  flex-direction: column;
  gap: 16px;
  padding: 0;
  overflow: hidden;
}

.twin-banner {
  display: flex;
  align-items: center;
  gap: 18px;
  padding: 20px 22px;
  color: #f8fafc;
  background:
    radial-gradient(420px 200px at 90% 0%, rgba(45, 212, 191, 0.2), transparent 64%),
    radial-gradient(360px 180px at 0% 100%, rgba(37, 99, 235, 0.28), transparent 64%),
    linear-gradient(125deg, #0f172a 0%, #162033 100%);
}

.twin-sphere-wrap {
  flex: 0 0 132px;
  width: 132px;
  height: 110px;
}

.twin-sphere {
  width: 100%;
  height: 100%;
  display: block;
}

.twin-halo { transform-origin: 90px 75px; animation: twin-spin 42s linear infinite; }
.ring-a { transform-origin: 90px 75px; animation: twin-spin 24s linear infinite; }
.ring-b { transform-origin: 90px 75px; animation: twin-spin 18s linear infinite reverse; }

@keyframes twin-spin {
  to { transform: rotate(360deg); }
}

.twin-meta {
  flex: 1 1 200px;
  min-width: 0;
}

.twin-eyebrow-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
}

.twin-eyebrow {
  font-family: var(--cf-font-mono);
  font-size: 10.5px;
  font-weight: 650;
  letter-spacing: 0.1em;
  color: #7dd3fc;
}

.twin-live {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-size: 11.5px;
  color: #99f6e4;
}

.twin-live i {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: #2dd4bf;
  box-shadow: 0 0 8px #2dd4bf;
}

.twin-name {
  margin: 4px 0 2px;
  font-size: 21px;
  font-weight: 700;
  color: #ffffff;
}

.twin-name small {
  margin-left: 6px;
  font-family: var(--cf-font-mono);
  font-size: 13px;
  font-weight: 500;
  color: #94a3b8;
}

.twin-sub {
  margin: 0;
  font-size: 12.5px;
  color: #cbd5e1;
}

.twin-banner-actions {
  margin-top: 10px;
}

.twin-ask-btn {
  border-color: rgba(125, 211, 252, 0.35);
  background: rgba(255, 255, 255, 0.08);
  color: #e0f2fe;
}

.twin-ask-btn:hover {
  border-color: #7dd3fc;
  background: rgba(56, 189, 248, 0.2);
  color: #ffffff;
}

.dossier-section {
  padding: 0 22px;
}

.twin-dossier > .engine-line {
  padding: 0 22px 18px;
  margin-top: auto;
}

.dossier-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 10px;
}

.dossier-label {
  font-size: 14px;
  font-weight: 650;
  color: var(--qh-text);
}

.dossier-link {
  font-size: 12.5px;
  font-weight: 600;
  color: var(--qh-primary);
  text-decoration: none;
}

.dossier-badges {
  display: flex;
  align-items: center;
  gap: 8px;
}

.risk-pill {
  font-size: 12.5px;
  color: var(--qh-text-sub);
}

.risk-pill b {
  font-family: var(--cf-font-mono);
  font-size: 15px;
  color: var(--qh-text);
}

.missing-tip {
  margin-bottom: 8px;
  font-size: 12px;
  color: var(--qh-orange);
}

.reason-ok {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 10px 12px;
  border-radius: 10px;
  background: var(--qh-teal-soft);
  color: #0f766e;
  font-size: 13px;
  font-weight: 550;
}

.reason-ok svg {
  width: 17px;
  height: 17px;
  flex: 0 0 17px;
  fill: none;
  stroke: currentColor;
  stroke-width: 2;
}

.reason-line {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.reason-chip {
  padding: 5px 10px;
  border-radius: 8px;
  background: #fef2f2;
  border: 1px solid #fecaca;
  color: #b91c1c;
  font-size: 12.5px;
  font-weight: 500;
}

.metric-tiles {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
}

.metric-tile {
  padding: 11px 13px;
  border-radius: 12px;
  background: #f8fafd;
  border: 1px solid var(--qh-border);
  display: flex;
  flex-direction: column;
  gap: 3px;
}

.metric-tile span {
  font-size: 12px;
  color: var(--qh-text-mute);
}

.metric-tile b {
  font-family: var(--cf-font-mono);
  font-size: 18px;
  font-weight: 700;
  color: var(--qh-text);
  font-variant-numeric: tabular-nums;
}

/* ---------- 岗位推荐区 ---------- */
.rec-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}

.rec-head-title {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.rec-sub {
  font-size: 12.5px;
  color: var(--qh-text-mute);
}

.rec-controls {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.rec-topn-label {
  font-size: 12.5px;
  color: var(--qh-text-sub);
}

.rec-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(272px, 1fr));
  gap: 14px;
}

.rec-cell {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 16px;
  border-radius: 14px;
  border: 1px solid var(--qh-border);
  background: #ffffff;
  cursor: pointer;
  transition: border-color 180ms ease, box-shadow 180ms ease, transform 180ms ease;
}

.rec-cell:hover {
  border-color: var(--qh-primary);
  box-shadow: 0 10px 24px -10px rgba(25, 81, 195, 0.22);
  transform: translateY(-2px);
}

.cell-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.cell-rank {
  padding: 2px 8px;
  border-radius: 6px;
  background: #f1f5f9;
  color: var(--qh-text-sub);
  font-family: var(--cf-font-mono);
  font-size: 11.5px;
  font-weight: 700;
}

.cell-score-wrap {
  display: inline-flex;
  align-items: baseline;
  gap: 5px;
}

.cell-score-label {
  font-size: 11px;
  color: var(--qh-text-mute);
}

.cell-score {
  font-family: var(--cf-font-mono);
  font-size: 17px;
  font-weight: 700;
  font-variant-numeric: tabular-nums;
}

.cell-title {
  font-size: 15.5px;
  font-weight: 700;
  color: var(--qh-text);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.cell-meta {
  font-size: 12.5px;
  color: var(--qh-text-mute);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.cell-salary-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.cell-salary {
  font-family: var(--cf-font-mono);
  font-size: 13px;
  font-weight: 650;
  color: var(--qh-primary);
}

.cell-dir {
  padding: 1px 7px;
  border-radius: 999px;
  background: #eaf0ff;
  color: var(--qh-primary-deep);
  font-size: 11px;
  font-weight: 600;
}

.cell-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
}

.mini-tag {
  padding: 2px 8px;
  border-radius: 999px;
  font-size: 11.5px;
  font-weight: 550;
  max-width: 100%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.mini-tag.hit { background: #e6f7f5; color: #0f766e; }
.mini-tag.gap { background: #fef6e6; color: #b45309; }
.mini-tag.more { background: #f1f5f9; color: var(--qh-text-sub); }

.cell-advice {
  font-size: 12.5px;
  color: var(--qh-text-sub);
  line-height: 1.5;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}

.cell-advice span {
  font-weight: 600;
  color: var(--qh-text);
}

.cell-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-top: auto;
  padding-top: 8px;
  border-top: 1px dashed #e2e8f0;
  font-size: 11.5px;
}

.cell-peer {
  color: var(--qh-text-mute);
}

.cell-detail-link {
  margin-left: auto;
  font-weight: 650;
  color: var(--qh-primary);
}

/* ---------- 流程申请 & 工作区直达 ---------- */
.wf-head {
  display: flex;
  align-items: baseline;
  gap: 12px;
  flex-wrap: wrap;
}

.wf-hint {
  font-size: 12.5px;
  color: var(--qh-text-mute);
}

.wf-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.wf-item {
  padding: 10px 14px;
  border: 1px solid var(--qh-border);
  border-radius: 10px;
  background: #f8fafd;
}

.wf-item-main {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}

.wf-name { font-size: 13.5px; font-weight: 650; }
.wf-err { font-size: 12px; color: var(--qh-red); }

.wf-item-sub {
  display: flex;
  gap: 14px;
  flex-wrap: wrap;
  margin-top: 5px;
  font-size: 12px;
  color: var(--qh-text-sub);
}

.wf-reject { color: var(--qh-red); }
.wf-ok { color: var(--qh-teal); }

.wf-apply {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}

.wf-apply.has-runs {
  margin-top: 12px;
  padding-top: 12px;
  border-top: 1px dashed var(--qh-border);
}

.wf-apply-label { font-size: 12.5px; color: var(--qh-text-mute); }

.wf-chip {
  display: inline-flex;
  align-items: baseline;
  gap: 8px;
  padding: 7px 14px;
  border: 1px solid #bde3de;
  border-radius: 999px;
  background: #f0fdfa;
  color: #0f766e;
  font-family: inherit;
  font-size: 12.5px;
  cursor: pointer;
}

.wf-chip:hover {
  border-color: var(--qh-teal);
  background: #e6f7f5;
}

.wf-chip-desc {
  color: #4b7d76;
  max-width: 320px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.quick-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 12px;
}

.quick-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 10px;
}

.quick-item {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 12px 14px;
  border: 1px solid var(--qh-border);
  border-radius: 12px;
  background: #f8fafd;
  text-decoration: none;
  transition: border-color 160ms ease, background-color 160ms ease, transform 160ms ease;
}

.quick-item:hover {
  border-color: var(--qh-primary);
  background: #ffffff;
  transform: translateY(-1px);
}

.quick-copy {
  display: flex;
  flex-direction: column;
  min-width: 0;
  flex: 1;
}

.quick-name {
  font-size: 14px;
  font-weight: 650;
  color: var(--qh-text);
}

.quick-desc {
  font-size: 12px;
  color: var(--qh-text-mute);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.qh-arrow {
  color: var(--qh-primary);
  font-size: 13px;
  opacity: 0.55;
}

.quick-item:hover .qh-arrow {
  opacity: 1;
}

.engine-line {
  margin-top: 12px;
  font-size: 12px;
  color: var(--qh-text-mute);
}

.err {
  color: var(--qh-red);
  margin-left: 8px;
}

/* ---------- 抽屉详情 ---------- */
.detail-shell {
  display: flex;
  flex-direction: column;
  height: 100%;
}

.detail-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  padding: 18px 22px;
  border-bottom: 1px solid var(--qh-border);
  background: #f8fafd;
}

.detail-eyebrow {
  display: block;
  font-family: var(--cf-font-mono);
  font-size: 11px;
  font-weight: 600;
  color: var(--qh-primary);
  margin-bottom: 2px;
}

.detail-title {
  font-size: 18px;
  font-weight: 700;
  color: var(--qh-text);
}

.detail-sub {
  margin-top: 2px;
  font-size: 13px;
  color: var(--qh-text-sub);
}

.icon-btn {
  width: 34px;
  height: 34px;
  border: 1px solid var(--qh-border);
  border-radius: 10px;
  background: #ffffff;
  cursor: pointer;
  display: inline-flex;
  align-items: center;
  justify-content: center;
}

.ico {
  width: 16px;
  height: 16px;
  fill: none;
  stroke: var(--qh-text-sub);
  stroke-width: 1.8;
}

.detail-body {
  padding: 18px 22px 28px;
  overflow-y: auto;
}

.detail-kpis {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
}

.kpi {
  padding: 10px 12px;
  border-radius: 10px;
  background: #f8fafd;
  border: 1px solid var(--qh-border);
}

.kpi.is-accent {
  grid-column: span 2;
  background: linear-gradient(135deg, #eaf0ff 0%, #e6f7f5 100%);
  border-color: #c5d6fb;
}

.kpi-label {
  font-size: 11.5px;
  color: var(--qh-text-mute);
}

.kpi-value {
  margin-top: 2px;
  font-family: var(--cf-font-mono);
  font-size: 22px;
  font-weight: 700;
  color: var(--qh-text);
}

.kpi-value.small {
  font-size: 14.5px;
  font-weight: 650;
}

.dim-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.dim-row {
  display: grid;
  grid-template-columns: 76px 1fr 56px;
  align-items: center;
  gap: 10px;
  font-size: 13px;
}

.dim-name { color: var(--qh-text-sub); }
.dim-bar {
  height: 8px;
  border-radius: 999px;
  background: #e2e8f0;
  overflow: hidden;
}
.dim-bar i {
  display: block;
  height: 100%;
  border-radius: 999px;
  background: linear-gradient(90deg, #1951c3, #0d9488);
}
.dim-value {
  text-align: right;
  font-family: var(--cf-font-mono);
  font-weight: 600;
}

.reason-block {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 12px;
  border-radius: 10px;
  background: #f8fafd;
  border: 1px solid var(--qh-border);
}

.reason-row {
  display: flex;
  gap: 8px;
  font-size: 13px;
  line-height: 1.55;
  color: var(--qh-text-sub);
}

.rk {
  flex: 0 0 64px;
  font-weight: 650;
  color: var(--qh-text);
}

.ul-hit,
.ul-gap,
.ol-action {
  margin: 6px 0 0;
  padding-left: 18px;
  font-size: 13.5px;
  line-height: 1.7;
  color: var(--qh-text-sub);
}

.comp-sec-head {
  justify-content: space-between;
}

.comp-loading {
  font-size: 13px;
  color: var(--qh-text-mute);
  padding: 8px 0;
}

.comp-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin-top: 8px;
}

.comp-cell {
  padding: 11px 13px;
  border-radius: 10px;
  border: 1px solid var(--qh-border);
  background: #f8fafd;
}

.comp-top {
  display: flex;
  align-items: center;
  gap: 8px;
}

.comp-cat {
  padding: 2px 7px;
  border-radius: 6px;
  background: #eaf0ff;
  color: var(--qh-primary);
  font-size: 11px;
  font-weight: 700;
}

.comp-name {
  font-size: 14px;
  font-weight: 650;
  color: var(--qh-text);
}

.comp-org,
.comp-why,
.comp-reward {
  margin-top: 4px;
  font-size: 12.5px;
  color: var(--qh-text-sub);
}

.comp-link {
  display: inline-block;
  margin-top: 6px;
  font-size: 12.5px;
  font-weight: 600;
  color: var(--qh-primary);
  text-decoration: none;
}

@media (max-width: 1100px) {
  .quick-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

@media (max-width: 720px) {
  .twin-banner {
    flex-direction: column;
    align-items: flex-start;
  }

  .onboard-pick,
  .quick-grid {
    grid-template-columns: 1fr;
  }
}

@media (prefers-reduced-motion: reduce) {
  .twin-halo,
  .ring-a,
  .ring-b {
    animation: none;
  }
}
</style>
