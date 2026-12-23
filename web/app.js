const { createApp } = Vue;

const TASKS = ['diagnosis', 'concurrency', 'sharding'];

const TEMPLATE = `
<div v-if="!meta" class="splash">{{ fatalError || '正在加载实训台…' }}</div>
<div v-else class="app-shell">
  <aside class="sidebar">
    <div class="brand">
      <div class="brand-mark">DB</div>
      <div>
        <div class="brand-name">云杉商城</div>
        <div class="brand-sub">大促数据库实训台</div>
      </div>
    </div>
    <nav class="nav">
      <button class="nav-item" :class="{ active: page === 'overview' }" @click="go('overview')">
        <span class="nav-code">00</span>
        <span class="nav-label">实训总览<small>场景、流程与进度</small></span>
      </button>
      <button v-for="t in navTasks" :key="t.key" class="nav-item" :class="{ active: page === t.key }" @click="go(t.key)">
        <span class="nav-code">{{ t.code }}</span>
        <span class="nav-label">{{ t.shortTitle }}<small>{{ t.focus }}</small></span>
        <span v-if="t.best !== null && t.best !== undefined" class="nav-score">{{ t.best }}</span>
      </button>
    </nav>
    <div class="sidebar-foot">
      <div class="env-chip"><span class="dot"></span><span>{{ meta.llm.source }}</span></div>
      <div>知识库 {{ meta.kb.doc_count }} 篇企业规范 / {{ meta.kb.chunk_count }} 个检索片段</div>
      <div>数据：{{ fmtNum(meta.dataset.orders) }} 订单 · {{ fmtNum(meta.dataset.order_items) }} 明细</div>
      <button class="link-btn" @click="openKb">查看企业规范库</button>
    </div>
  </aside>

  <main class="main">
    <!-- ================= OVERVIEW ================= -->
    <section v-if="page === 'overview'" class="page overview">
      <div class="hero">
        <div class="hero-main">
          <div class="hero-eyebrow">{{ meta.site.course }}</div>
          <h1 class="hero-title">{{ meta.site.name }}</h1>
          <p class="hero-desc">
            双 11 前夕，你是云杉商城新入职的数据库运维工程师。三张真实工单压在你面前：
            慢查询拖慢“我的订单”接口、秒杀压测出现超卖、订单表一年后将增长到 1.5 亿行。
            每个任务都要提交可执行方案，由真实数据库 / 并发回放 / 容量沙盘验证，再交由 AI 变更评审官逐条裁决定稿。
          </p>
          <div class="hero-chips">
            <span class="hero-chip">企业：{{ meta.site.company }}</span>
            <span class="hero-chip">角色：{{ meta.site.role }}</span>
            <span class="hero-chip">{{ meta.site.countdown }}</span>
            <span class="hero-chip">0 停服窗口</span>
          </div>
        </div>
        <div class="hero-stats">
          <div class="hero-stat"><strong>{{ fmtNum(meta.dataset.orders) }}</strong><span>orders 订单表（真实可查）</span></div>
          <div class="hero-stat"><strong>{{ fmtNum(meta.dataset.order_items) }}</strong><span>order_items 订单明细</span></div>
          <div class="hero-stat"><strong>{{ meta.dataset.users.toLocaleString('en-US') }}</strong><span>users 用户</span></div>
          <div class="hero-stat"><strong>{{ meta.dataset.products.toLocaleString('en-US') }}</strong><span>products 商品</span></div>
        </div>
      </div>

      <div class="section">
        <div class="section-head">
          <div>
            <h2>一次完整的数据库决策闭环</h2>
            <p>不是刷题，也不是聊天框：每一步都要产出可执行方案，并接受真实执行结果与证据核验。</p>
          </div>
        </div>
        <div class="flow-grid">
          <div v-for="f in meta.flow" :key="f.step" class="flow-step">
            <span class="flow-step-code">{{ f.step }}</span>
            <h4>{{ f.title }}</h4>
            <p>{{ f.desc }}</p>
          </div>
        </div>
      </div>

      <div class="section">
        <div class="section-head">
          <div>
            <h2>三张企业工单</h2>
            <p>同一家公司、同一个岗位、同一场大促：选择一张工单开始做决策。</p>
          </div>
        </div>
        <div class="task-cards">
          <div v-for="card in overviewTaskCards" :key="card.key" class="task-card">
            <div class="task-card-top">
              <span class="task-card-code">工单 {{ card.code }}</span>
              <span class="task-card-focus">{{ card.focus }}</span>
            </div>
            <h3>{{ card.title }}</h3>
            <p class="task-card-desc">{{ card.desc }}</p>
            <div class="task-card-deliver">{{ card.deliver }}</div>
            <div class="task-card-foot">
              <span class="status-badge" :class="{ done: card.best !== null }">
                {{ card.best !== null ? '最佳定稿分 ' + card.best : '尚未定稿' }}
              </span>
              <button class="btn btn-primary btn-sm" @click="go(card.key)">进入工单</button>
            </div>
          </div>
        </div>
      </div>

      <div class="ai-strip">
        <div class="card">
          <div class="eyebrow">大模型功能 · 实质影响学习任务</div>
          <h3>AI 变更评审官：不是聊天框，而是方案的对抗性审查者</h3>
          <p>
            提交方案并得到实测分后，必须送交 AI 评审官。评审官基于规则引擎、真实执行指标与企业知识库（RAG 检索）生成结构化评审单，
            并固定混入需要你用证据核验的建议。你需要逐条选择“采纳 / 驳回”并选出支撑判断的证据；处理完所有评审项才能定稿。
            盲从或乱驳回都会丢分，定稿分 = 方案实测分 × 80% + 评审质控分 × 20%。
          </p>
          <div class="ai-dot-list">
            <span class="chip chip-code">规则引擎 ground truth</span>
            <span class="chip chip-code">BM25 知识库检索</span>
            <span class="chip chip-code">结构化 JSON 评审单</span>
            <span class="chip chip-code">可疑建议核验</span>
            <span class="chip chip-code">采纳 / 驳回计分</span>
          </div>
        </div>
        <div class="card">
          <div class="eyebrow">当前运行状态</div>
          <h3>{{ meta.llm.source }}</h3>
          <p>{{ meta.llm.configured ? '已配置大模型 API，评审措辞与摘要由大模型润色，规则引擎与知识库检索保持不变。' : '未配置大模型 API 时使用本地规则评审模板 + RAG 引用，功能与评分完全可用；在 .env 中配置 LLM_API_KEY 后自动切换为大模型润色。' }}</p>
          <p>知识库：{{ meta.kb.doc_count }} 篇自编企业规范与事故复盘，共 {{ meta.kb.chunk_count }} 个检索片段。</p>
          <div>
            <button class="btn btn-ghost btn-sm" @click="openKb">查看企业规范库</button>
          </div>
        </div>
      </div>
    </section>

    <!-- ================= TASK PAGE ================= -->
    <section v-else-if="tm" class="page task-page">
      <header class="task-header">
        <div>
          <div class="eyebrow">{{ tm.subtitle }}</div>
          <h1>{{ tm.title }}</h1>
        </div>
        <div class="task-header-side">
          <span class="pill pill-time">{{ meta.site.countdown }}</span>
          <span v-if="s.progress && s.progress.best_score !== null && s.progress.best_score !== undefined" class="pill pill-score">最佳定稿分 {{ s.progress.best_score }}</span>
          <span v-if="s.progress && s.progress.attempts" class="pill pill-ai">已提交 {{ s.progress.attempts }} 次</span>
        </div>
      </header>

      <div class="task-grid">
        <!-- ---------------- LEFT: workorder + form ---------------- -->
        <div class="task-col">
          <article class="card workorder">
            <!-- diagnosis workorder -->
            <template v-if="page === 'diagnosis'">
              <div class="workorder-meta">
                <span class="wo-code">工单 01</span>
                <span class="wo-chip danger">慢查询告警</span>
                <span class="wo-chip">P99 4.8s</span>
                <span class="wo-chip">关联查询</span>
              </div>
              <p class="narrative">
                双 11 前 48 小时，监控显示“我的订单列表”接口 P99 冲高到 4.8s，慢查询日志捕获到下面这条关联查询。
                你是新入职 DBA，需要在不改变接口返回数据的前提下，提交 SQL 改写与索引方案，由真实数据库验证耗时、执行计划与维护成本。
              </p>
              <div class="callout"><strong>企业约束：</strong>{{ tm.enterprise_limits }} {{ tm.params_note }}</div>
              <div class="subsection">
                <h4>核心表结构（SQLite 真实种子数据）</h4>
                <pre class="code-block small">{{ schemaSummary }}</pre>
              </div>
              <div class="subsection">
                <h4>数据分布（实测）</h4>
                <div class="dist-list">
                  <div v-for="row in tm.stats.status_rows" :key="row.status" class="dist-row">
                    <span class="dist-label">{{ row.status }}</span>
                    <div class="bar-track"><div class="bar-fill" :style="{ width: row.ratio + '%' }"></div></div>
                    <span class="dist-val">{{ row.ratio }}% · {{ fmtNum(row.count) }}</span>
                  </div>
                </div>
                <p class="caption">共 {{ fmtNum(tm.stats.orders) }} 笔订单 / {{ fmtNum(tm.stats.order_items) }} 条明细。评测时使用 4 组隐藏参数，对比结果集与多次采样中位耗时。</p>
              </div>
              <div class="subsection">
                <h4>慢查询（接口“我的订单列表”）</h4>
                <pre class="code-block">{{ tm.slow_sql }}</pre>
              </div>
            </template>

            <!-- concurrency workorder -->
            <template v-if="page === 'concurrency'">
              <div class="workorder-meta">
                <span class="wo-code">工单 02</span>
                <span class="wo-chip danger">压测出现超卖</span>
                <span class="wo-chip">200 并发请求</span>
                <span class="wo-chip">0 超卖目标</span>
              </div>
              <p class="narrative">
                秒杀压测中，库存被扣成了负数，同时有大量请求在锁等待中失败。库存服务负责人要求你重新设计库存扣减方案：
                选择并发编排模式、写出扣减 SQL、配置重试参数，并用真实并发回放证明方案既能售罄、又不超卖。
              </p>
              <div class="scenario-grid">
                <div class="scenario-tile"><strong>{{ tm.scenario.initial_stock }}</strong><span>初始库存（件）</span></div>
                <div class="scenario-tile"><strong>{{ tm.scenario.total_requests }}</strong><span>并发下单请求</span></div>
                <div class="scenario-tile"><strong>{{ tm.scenario.workers }}</strong><span>并发工作线程</span></div>
                <div class="scenario-tile"><strong>{{ tm.scenario.sku_id }}</strong><span>秒杀 SKU</span></div>
                <div class="scenario-tile"><strong>{{ tm.scenario.qty_per_request }}</strong><span>每请求购买数量</span></div>
                <div class="scenario-tile"><strong>{{ tm.scenario.busy_timeout_ms }} ms</strong><span>锁等待超时</span></div>
              </div>
              <div class="subsection">
                <h4>验收目标</h4>
                <ul class="target-list">
                  <li v-for="(t, i) in tm.targets" :key="i">{{ t }}</li>
                </ul>
              </div>
              <div class="callout">执行引擎：SQLite WAL + 真实多线程，每个请求使用独立连接；评测会真实执行 200 个下单请求（单次约 0.3~1 秒），统计超卖、锁冲突、重试、吞吐与 P95。</div>
            </template>

            <!-- sharding workorder -->
            <template v-if="page === 'sharding'">
              <div class="workorder-meta">
                <span class="wo-code">工单 03</span>
                <span class="wo-chip danger">容量预警</span>
                <span class="wo-chip">8000 万行 → 1.5 亿行</span>
                <span class="wo-chip">DDL 4 小时</span>
              </div>
              <p class="narrative">
                orders 表当前已有 8000 万行，按当前增速 12 个月后将达到 1.5 亿行；一条结构变更 DDL 预计耗时 4 小时，早已超过大促变更窗口。
                请你给出未来 12 个月的演进方案：冷热归档、分片 / 分区策略、是否建设异构路由索引与读写分离，并说明权衡。
              </p>
              <div class="scenario-grid">
                <div class="scenario-tile"><strong>8000 万</strong><span>当前 orders 行数</span></div>
                <div class="scenario-tile"><strong>1.5 亿</strong><span>12 个月后行数</span></div>
                <div class="scenario-tile"><strong>625 万</strong><span>月均新增订单</span></div>
                <div class="scenario-tile"><strong>4 小时</strong><span>当前单表 DDL 耗时</span></div>
                <div class="scenario-tile"><strong>2500 TPS</strong><span>大促峰值写入</span></div>
                <div class="scenario-tile"><strong>3 万 QPS</strong><span>大促峰值读取</span></div>
              </div>
              <div class="subsection">
                <h4>访问模式与在线 SLA</h4>
                <div class="table-wrap">
                  <table class="data-table">
                    <thead><tr><th>访问模式</th><th>占比</th><th>过滤条件</th><th>SLA 目标</th></tr></thead>
                    <tbody>
                      <tr v-for="ap in tm.access_patterns" :key="ap.key">
                        <td>{{ ap.label }}</td>
                        <td class="num">{{ ap.share }}%</td>
                        <td>{{ ap.filter }}</td>
                        <td>{{ ap.target }}</td>
                      </tr>
                    </tbody>
                  </table>
                </div>
              </div>
              <div class="subsection">
                <h4>企业约束</h4>
                <ul class="target-list">
                  <li v-for="(c, i) in tm.scenario.constraints" :key="i">{{ c }}</li>
                </ul>
              </div>
            </template>

            <div class="callout" v-if="page === 'sharding'">
              说明：沙盘结果基于公开的确定性容量模型估算，用于训练决策权衡，不代表真实压测。任一在线链路未达标时，总分按 SLA 硬约束封顶 78 分。
            </div>
          </article>

          <!-- ---------------- FORM ---------------- -->
          <article class="card form-card">
            <div class="form-head">
              <span class="step-chip">提交变更方案</span>
              <h3 v-if="page === 'diagnosis'">改写 SQL 与索引设计</h3>
              <h3 v-if="page === 'concurrency'">并发编排与扣减 SQL</h3>
              <h3 v-if="page === 'sharding'">容量与分片方案配置</h3>
            </div>

            <!-- diagnosis form -->
            <template v-if="page === 'diagnosis'">
              <label class="field-label">① 改写后的 SQL <span>只读 SELECT / WITH，保留 :user_id 与 :since</span></label>
              <textarea v-model="s.form.sql_text" class="code-input" rows="8" spellcheck="false"></textarea>
              <label class="field-label">② 索引 DDL <span>仅 CREATE INDEX，企业预算每月最多 2 个新索引</span></label>
              <textarea v-model="s.form.index_ddl" class="code-input" rows="3" spellcheck="false" placeholder="CREATE INDEX idx_orders_... ON orders(user_id, status, created_at);"></textarea>
              <label class="field-label">③ 决策理由 <span>必填：说明索引列顺序、关联索引与成本权衡</span></label>
              <textarea v-model="s.form.reason" class="code-input" rows="3" placeholder="例如：user_id 与 status 是等值条件放在联合索引前两列，created_at 用于范围过滤与 ORDER BY；同时为 order_items(order_id) 补关联列索引。"></textarea>
              <div class="form-actions">
                <button class="btn btn-primary btn-block" :disabled="s.busy" @click="submitTask">
                  <span v-if="s.busy" class="spinner"></span>
                  {{ s.busy ? '正在真实执行并校验结果…' : (isFinalized ? '以当前方案提交新一轮' : '提交方案，运行真实评测') }}
                </button>
                <span class="caption">评测动作：真实建索引 → EXPLAIN QUERY PLAN → 4 组参数结果比对 → 多次采样计时 → 删除临时索引。</span>
              </div>
            </template>

            <!-- concurrency form -->
            <template v-if="page === 'concurrency'">
              <label class="field-label">① 并发编排模式 <span>决定读、写、事务边界如何执行</span></label>
              <div class="pattern-grid">
                <button v-for="p in tm.patterns" :key="p.value" type="button" class="pattern-option" :class="{ active: s.form.pattern === p.value }" @click="s.form.pattern = p.value">
                  <span class="pattern-radio"></span>
                  <div>
                    <strong>{{ p.label }}</strong>
                    <p>{{ p.desc }}</p>
                  </div>
                </button>
              </div>
              <label class="field-label">② 库存扣减 SQL <span>单条 UPDATE，支持命名参数</span></label>
              <textarea v-model="s.form.deduct_sql" class="code-input" rows="3" spellcheck="false" placeholder="UPDATE inventory SET stock = stock - :qty WHERE sku_id = :sku_id AND stock >= :qty"></textarea>
              <details class="helper">
                <summary>可用占位参数</summary>
                <ul>
                  <li v-for="ph in tm.placeholders" :key="ph.name"><code>{{ ph.name }}</code> {{ ph.desc }}</li>
                </ul>
              </details>
              <div class="field-row">
                <div class="field-col">
                  <label class="field-label">③ 最大重试次数 <span>0~10</span></label>
                  <input v-model.number="s.form.max_retries" class="text-input" type="number" min="0" max="10" step="1" />
                </div>
                <div class="field-col">
                  <label class="field-label">④ 退避时间 <span>0~200 ms</span></label>
                  <input v-model.number="s.form.backoff_ms" class="text-input" type="number" min="0" max="200" step="5" />
                </div>
              </div>
              <label class="field-label">⑤ 决策理由 <span>必填：说明一致性、吞吐与重试之间的权衡</span></label>
              <textarea v-model="s.form.reason" class="text-input" rows="3" placeholder="例如：把库存判断与扣减放在同一条原子 UPDATE 中，售罄时影响行数为 0；对 SQLITE_BUSY 锁冲突配置 3 次重试与 10ms 退避，避免瞬时并发失败。"></textarea>
              <div class="form-actions">
                <button class="btn btn-primary btn-block" :disabled="s.busy" @click="submitTask">
                  <span v-if="s.busy" class="spinner"></span>
                  {{ s.busy ? '正在并发回放 200 个下单请求…' : (isFinalized ? '以当前方案提交新一轮' : '提交方案，回放 200 个并发请求') }}
                </button>
                <span class="caption">评测动作：预检 SQL → 启动 32 个线程并发执行 200 次下单 → 统计超卖、失败、重试、吞吐与 P95。</span>
              </div>
            </template>

            <!-- sharding form -->
            <template v-if="page === 'sharding'">
              <label class="field-label">① 冷数据归档 <span>订单需保留 24 个月可查，归档不等于删除</span></label>
              <div class="option-grid">
                <button v-for="o in tm.archive_options" :key="o.value" type="button" class="option-card" :class="{ active: s.form.archive_months === o.value }" @click="s.form.archive_months = o.value">
                  <strong>{{ o.label }}</strong>
                  <span>{{ o.desc }}</span>
                </button>
              </div>
              <label class="field-label">② 分片 / 分区策略 <span>决定查询能否路由到单个分片</span></label>
              <div class="option-grid">
                <button v-for="m in tm.shard_modes" :key="m.value" type="button" class="option-card" :class="{ active: s.form.shard_mode === m.value }" @click="s.form.shard_mode = m.value">
                  <strong>{{ m.label }}</strong>
                  <span>{{ m.desc }}</span>
                </button>
              </div>
              <p class="caption" v-if="s.form.shard_mode === 'time_month'">按 created_at 月分区：分区数将由在线保留窗口自动确定，共 {{ shardingPartitionHint }} 个分区。</p>
              <label class="field-label">③ 分片数量 <span>{{ s.form.shard_mode === 'none' ? '不分片时不生效' : (s.form.shard_mode === 'time_month' ? '时间分区自动决定分区数' : '分片越多单分片越小，但成本上升') }}</span></label>
              <div class="segmented">
                <button v-for="c in tm.shard_counts" :key="c" type="button" class="seg-btn" :class="{ active: s.form.shard_count === c && isHashMode }" :disabled="!isHashMode" @click="s.form.shard_count = c">{{ c }} 片</button>
              </div>
              <label class="field-label">④ 配套能力 <span>会增加成本与同步 / 延迟风险</span></label>
              <div class="switch-list">
                <label class="switch-row">
                  <div class="switch-text">
                    <strong>异构路由索引（ES / 映射表）</strong>
                    <span>为非分片键查询记录“业务键 → 分片 / 订单号”，把广播查询变成单分片查询。</span>
                  </div>
                  <div class="switch">
                    <input type="checkbox" v-model="s.form.hetero_index" />
                    <span class="switch-slider"></span>
                  </div>
                </label>
                <label class="switch-row">
                  <div class="switch-text">
                    <strong>读写分离（只读副本）</strong>
                    <span>把查询流量分流到只读副本，降低读延迟；代价是主从延迟与额外成本。</span>
                  </div>
                  <div class="switch">
                    <input type="checkbox" v-model="s.form.read_write_split" />
                    <span class="switch-slider"></span>
                  </div>
                </label>
              </div>
              <label class="field-label">⑤ 决策理由 <span>必填：说明分片键与访问模式、归档窗口与成本之间的权衡</span></label>
              <textarea v-model="s.form.reason" class="text-input" rows="3" placeholder="例如：用户查单占 40% 流量，按 user_id 分片并保留近 12 个月热数据；商家与订单号查询用异构路由索引避免广播，同时接受其同步维护成本。"></textarea>
              <div class="form-actions">
                <button class="btn btn-primary btn-block" :disabled="s.busy" @click="submitTask">
                  <span v-if="s.busy" class="spinner"></span>
                  {{ s.busy ? '正在运行容量与流量沙盘…' : (isFinalized ? '以当前方案提交新一轮' : '提交方案，运行容量沙盘') }}
                </button>
                <span class="caption">评测动作：按 12 个月后 1.5 亿行规模估算在线链路 P99、跨分片比例、DDL 时长、资源成本与运维风险。</span>
              </div>
            </template>
          </article>
        </div>

        <!-- ---------------- RIGHT: result + review ---------------- -->
        <div class="task-col">
          <article v-if="!sub" class="card empty-result">
            <span class="empty-badge">等待方案</span>
            <h3>提交方案后，真实执行引擎会给出量化反馈</h3>
            <p>左侧填写你的决策方案并提交。这里会展示真实评测得分、关键指标与逐项拆解；随后你可以把方案送交 AI 变更评审官，逐条裁决定稿。</p>
            <ul class="empty-list">
              <li><template v-if="page === 'diagnosis'">在真实 SQLite 上建索引、跑执行计划、比对 4 组隐藏参数结果与耗时</template><template v-else-if="page === 'concurrency'">在真实 SQLite 上多线程回放 200 个下单请求，暴露超卖与锁冲突</template><template v-else>按 12 个月后 1.5 亿行规模预测 P99、跨分片、DDL 与成本</template></li>
              <li>得分拆解会指出正确性、性能、成本与风险的具体差距</li>
              <li>AI 评审官生成评审单，需逐条用证据采纳或驳回后才能定稿</li>
            </ul>
          </article>

          <template v-if="sub">
            <article class="card result-card">
              <div class="result-head">
                <div class="score-ring" :class="toneClass(isFinalized ? sub.final_score : sub.base_score)" :style="ringStyle(isFinalized ? sub.final_score : sub.base_score)">
                  <div class="score-inner">
                    <span class="score-num">{{ fmtScore(isFinalized ? sub.final_score : sub.base_score) }}</span>
                    <span class="score-outof">/ 100</span>
                  </div>
                </div>
                <div class="result-headline">
                  <div class="result-eyebrow">{{ isFinalized ? '定稿分 · 方案实测 80% + 评审质控 20%' : '方案实测分 · 完成 AI 评审后定稿' }}</div>
                  <h3 :class="toneClass(isFinalized ? sub.final_score : sub.base_score)">{{ result.verdict }}</h3>
                  <div class="score-strip">
                    <span>方案实测 <strong>{{ fmtScore(sub.base_score) }}</strong></span>
                    <span v-if="sub.review_score !== null && sub.review_score !== undefined">评审质控 <strong>{{ fmtScore(sub.review_score) }}</strong></span>
                    <span v-if="isFinalized">定稿 <strong>{{ fmtScore(sub.final_score) }}</strong></span>
                    <span class="muted">提交时间 {{ sub.created_at }}</span>
                  </div>
                </div>
              </div>

              <div class="breakdown-list">
                <div v-for="b in result.breakdown" :key="b.key" class="breakdown-row">
                  <div class="breakdown-top"><span>{{ b.label }}</span><span class="mono">{{ b.score }} / {{ b.max }}</span></div>
                  <div class="bar-track"><div class="bar-fill" :style="{ width: barPct(b) + '%' }"></div></div>
                  <p class="caption">{{ b.hint }}</p>
                </div>
              </div>
              <p class="caption" v-if="result.capped && result.raw_score">原始得分 {{ result.raw_score }}，已触发硬约束 / 规范封顶，封顶后 {{ result.score }}。</p>

              <!-- diagnosis metrics -->
              <div class="metrics-section" v-if="page === 'diagnosis'">
                <h4>真实执行指标</h4>
                <div class="metric-grid">
                  <div class="metric"><span>基准中位耗时</span><strong>{{ result.metrics.baseline_ms }}<small>ms</small></strong></div>
                  <div class="metric"><span>方案中位耗时</span><strong>{{ result.metrics.learner_ms }}<small>ms</small></strong></div>
                  <div class="metric good"><span>真实加速比</span><strong>{{ result.metrics.speedup }}<small>x</small></strong></div>
                  <div class="metric" :class="result.metrics.tests_passed === result.metrics.tests_total ? 'good' : 'danger'"><span>隐藏参数一致</span><strong>{{ result.metrics.tests_passed }}/{{ result.metrics.tests_total }}</strong></div>
                </div>
                <div class="subsection" v-if="result.metrics.new_indexes.length">
                  <h4>本次新增索引</h4>
                  <div class="chip-row">
                    <span class="chip chip-code" v-for="idx in result.metrics.new_indexes" :key="idx.name">{{ idx.name }} → {{ idx.table }}({{ idx.columns.join(', ') }})</span>
                  </div>
                </div>
                <div class="subsection">
                  <h4>执行计划对比（EXPLAIN QUERY PLAN）</h4>
                  <div class="plan-grid">
                    <div><h4>基准（无索引）</h4><pre class="code-block small">{{ linesText(result.metrics.baseline_plan) }}</pre></div>
                    <div><h4>你的方案</h4><pre class="code-block small">{{ linesText(result.metrics.learner_plan) }}</pre></div>
                  </div>
                </div>
                <div class="subsection" v-if="diagnosisFlagTexts.length">
                  <h4>执行与索引风险标记</h4>
                  <div class="chip-row">
                    <span class="chip chip-warn" v-for="(t, i) in diagnosisFlagTexts" :key="i">{{ t }}</span>
                  </div>
                </div>
              </div>

              <!-- concurrency metrics -->
              <div class="metrics-section" v-if="page === 'concurrency'">
                <h4>真实并发回放结果（{{ result.metrics.total_requests }} 请求 / {{ result.metrics.worker_count }} 线程）</h4>
                <div class="metric-grid">
                  <div class="metric good"><span>成功下单</span><strong>{{ result.metrics.success }}<small>单</small></strong></div>
                  <div class="metric" :class="result.metrics.oversell > 0 ? 'danger' : 'good'"><span>超卖订单</span><strong>{{ result.metrics.oversell }}<small>单</small></strong></div>
                  <div class="metric" :class="result.metrics.oversell > 0 ? 'danger' : ''"><span>最终库存</span><strong>{{ result.metrics.remaining_stock }}<small>件</small></strong></div>
                  <div class="metric" :class="result.metrics.errors > 0 ? 'danger' : 'good'"><span>锁冲突 / 最终失败</span><strong>{{ result.metrics.errors }}<small>次</small></strong></div>
                  <div class="metric"><span>累计重试</span><strong>{{ result.metrics.retries_used }}<small>次</small></strong></div>
                  <div class="metric"><span>吞吐</span><strong>{{ result.metrics.throughput }}<small>req/s</small></strong></div>
                  <div class="metric"><span>P95 延迟</span><strong>{{ result.metrics.p95_ms }}<small>ms</small></strong></div>
                  <div class="metric"><span>总耗时</span><strong>{{ result.metrics.elapsed_ms }}<small>ms</small></strong></div>
                </div>
                <details class="error-detail" v-if="result.metrics.error_samples && result.metrics.error_samples.length">
                  <summary>查看失败样例（{{ result.metrics.error_samples.length }} 类）</summary>
                  <pre class="code-block small">{{ linesText(result.metrics.error_samples) }}</pre>
                </details>
              </div>

              <!-- sharding metrics -->
              <div class="metrics-section" v-if="page === 'sharding'">
                <h4>容量沙盘预测（12 个月后规模）</h4>
                <div class="metric-grid">
                  <div class="metric"><span>在线行数</span><strong>{{ fmtRows(result.metrics.online_rows) }}</strong></div>
                  <div class="metric"><span>最大分片 / 分区行数</span><strong>{{ fmtRows(result.metrics.max_shard_rows) }}</strong></div>
                  <div class="metric"><span>分片 / 分区数量</span><strong>{{ result.metrics.shards_effective }}</strong></div>
                  <div class="metric"><span>单表 DDL 预计</span><strong>{{ result.metrics.ddl_hours }}<small>小时</small></strong></div>
                  <div class="metric" :class="result.metrics.cross_shard_ratio > 0.2 ? 'danger' : 'good'"><span>跨分片读占比</span><strong>{{ (result.metrics.cross_shard_ratio * 100).toFixed(1) }}<small>%</small></strong></div>
                  <div class="metric"><span>资源成本指数</span><strong>{{ result.metrics.cost_units }}</strong></div>
                  <div class="metric"><span>归档保留</span><strong class="metric-text">{{ archiveLabel(sub.payload.archive_months) }}</strong></div>
                  <div class="metric"><span>分片策略</span><strong class="metric-text">{{ shardModeLabel(sub.payload.shard_mode) }}</strong></div>
                </div>
                <div class="subsection">
                  <h4>在线链路 P99 预测 vs 目标</h4>
                  <div class="table-wrap">
                    <table class="data-table path-table">
                      <thead><tr><th>链路</th><th>预测 P99</th><th>目标</th><th>结果</th><th>路由</th></tr></thead>
                      <tbody>
                        <tr v-for="p in result.metrics.paths" :key="p.key">
                          <td>{{ p.label }}</td>
                          <td class="num">{{ p.latency_ms }} ms</td>
                          <td class="num">≤ {{ p.target_ms }} ms</td>
                          <td :class="p.met ? 'status-met' : 'status-fail'">{{ p.met ? '达标' : '未达标' }}</td>
                          <td><span class="route-tag" :class="{ broadcast: !p.routed_single }">{{ p.routed_single ? '单分片 / 裁剪' : '跨分片广播' }}</span></td>
                        </tr>
                      </tbody>
                    </table>
                  </div>
                </div>
                <div class="subsection" v-if="result.metrics.risks && result.metrics.risks.length">
                  <h4>运维与变更风险项</h4>
                  <div class="risk-list">
                    <div v-for="(r, i) in result.metrics.risks" :key="i" class="risk-item" :class="r.level">
                      <span class="risk-dot"></span>
                      <span class="risk-text">{{ r.text }}</span>
                      <span class="risk-deduct">-{{ r.deduction }}</span>
                    </div>
                  </div>
                </div>
              </div>
            </article>

            <!-- pending review -->
            <article v-if="!review" class="card review-pending">
              <div class="eyebrow">下一步 · 人机协作评审</div>
              <h3>送交 AI 变更评审官</h3>
              <p>
                评审官会结合你的方案、真实执行指标与企业规范库（RAG 检索）生成结构化评审单。
                评审单中可能包含不完全适用于当前上下文的建议，它们会固定进入下一步，由你用实测证据逐条核验。
              </p>
              <div class="pending-hint">未处理完评审项无法定稿；定稿分 = 方案实测分 × 80% + 评审质控分 × 20%。被采纳的评审项可修改方案后重新提交，刷新方案分。</div>
              <button class="btn btn-primary" :disabled="s.busy" @click="requestReview">
                <span v-if="s.busy" class="spinner"></span>
                {{ s.busy ? '评审官正在检索企业规范…' : '请 AI 评审官生成评审单' }}
              </button>
            </article>

            <!-- review -->
            <article v-else class="card review-card">
              <header class="review-head">
                <div>
                  <div class="eyebrow">人机协作决策</div>
                  <h3>AI 变更评审官</h3>
                </div>
                <div class="review-meta">
                  <span class="pill pill-ai">{{ review.meta.source }}</span>
                  <span class="caption">知识库 {{ review.meta.kb_docs }} 篇 · {{ review.meta.kb_chunks }} 个片段</span>
                </div>
              </header>
              <p class="review-summary">{{ review.summary }}</p>
              <div class="callout callout-info">
                <strong>审查规则：</strong>评审官可能基于片面规范给出不适用于当前上下文的建议。请结合 EXPLAIN、压测统计、数据分布或沙盘结果逐条判断：该采纳的采纳，可疑的驳回并选出支撑证据。每条评审项占等分，判断正确得 60%，证据正确得 40%。
              </div>

              <div class="review-list">
                <div v-for="it in review.items" :key="it.item_id" class="review-item">
                  <div class="review-item-head">
                    <span class="sev-tag" :class="'sev-' + it.severity">{{ it.severity_label }}</span>
                    <span class="item-id">{{ it.item_id }}</span>
                    <h4>{{ it.title }}</h4>
                  </div>
                  <p class="review-detail">{{ it.detail }}</p>
                  <div class="suggestion-box">
                    <span>AI 建议动作</span>
                    <p>{{ it.suggestion }}</p>
                  </div>
                  <details class="citations" v-if="it.citations.length">
                    <summary>企业规范引用（{{ it.citations.length }}）</summary>
                    <div v-for="c in it.citations" :key="c.id" class="citation">
                      <div class="citation-head"><span class="cite-id">{{ c.id }}</span><span>{{ c.title }}</span></div>
                      <p>{{ c.snippet }}</p>
                    </div>
                  </details>

                  <!-- 未定稿：裁决 -->
                  <div v-if="!isFinalized && s.decisions[it.item_id]" class="adjudication">
                    <div class="adjudication-row">
                      <span class="field-mini-label">我的判断</span>
                      <div class="decision-toggle">
                        <button type="button" class="accept" :class="{ active: s.decisions[it.item_id].decision === 'accept' }" @click="setDecision(it.item_id, 'accept')">采纳建议</button>
                        <button type="button" class="reject" :class="{ active: s.decisions[it.item_id].decision === 'reject' }" @click="setDecision(it.item_id, 'reject')">驳回建议</button>
                      </div>
                    </div>
                    <div class="evidence-list">
                      <span class="field-mini-label">判断依据（必选）</span>
                      <label v-for="opt in it.evidence_options" :key="opt.id" class="evidence-option" :class="{ active: s.decisions[it.item_id].evidence_id === opt.id }">
                        <input type="radio" :name="page + '-' + it.item_id" :value="opt.id" v-model="s.decisions[it.item_id].evidence_id" />
                        <span class="ev-id">{{ opt.id }}</span>
                        <span class="ev-text">{{ opt.text }}</span>
                      </label>
                    </div>
                    <input class="text-input small-input" type="text" v-model="s.decisions[it.item_id].note" placeholder="补充理由（可选）：例如引用 EXPLAIN 扫描行数、超卖数据或访问模式占比" />
                  </div>

                  <!-- 已定稿：反馈 -->
                  <div v-if="isFinalized && feedbackMap[it.item_id]" class="feedback">
                    <div class="feedback-tags">
                      <span class="fb-tag" :class="feedbackMap[it.item_id].decision_correct ? 'fb-ok' : 'fb-bad'">判断{{ feedbackMap[it.item_id].decision_correct ? '正确' : '错误' }}</span>
                      <span class="fb-tag" :class="feedbackMap[it.item_id].evidence_correct ? 'fb-ok' : 'fb-bad'">证据{{ feedbackMap[it.item_id].evidence_correct ? '正确' : '错误' }}</span>
                      <span class="caption">你的裁决：{{ feedbackMap[it.item_id].decision === 'accept' ? '采纳' : '驳回' }} · 证据 {{ feedbackMap[it.item_id].evidence_id }} · 应{{ feedbackMap[it.item_id].correct_decision === 'accept' ? '采纳' : '驳回' }}</span>
                    </div>
                    <div class="evidence-review">
                      <div v-for="opt in it.evidence_options" :key="opt.id" class="evidence-static" :class="{ correct: opt.id === feedbackMap[it.item_id].correct_evidence, chosen: opt.id === feedbackMap[it.item_id].evidence_id && opt.id !== feedbackMap[it.item_id].correct_evidence }">
                        <span class="ev-id">{{ opt.id }}</span>
                        <span class="ev-text">{{ opt.text }}</span>
                        <span class="ev-mark" v-if="opt.id === feedbackMap[it.item_id].correct_evidence">正确证据</span>
                        <span class="ev-mark chosen-mark" v-else-if="opt.id === feedbackMap[it.item_id].evidence_id">你的选择</span>
                      </div>
                    </div>
                    <p class="feedback-explain"><strong>评审解析：</strong>{{ feedbackMap[it.item_id].explanation }}</p>
                    <p class="caption" v-if="feedbackMap[it.item_id].note">你的补充：{{ feedbackMap[it.item_id].note }}</p>
                  </div>
                </div>
              </div>

              <div v-if="!isFinalized" class="adjudicate-footer">
                <span class="caption">已处理 {{ decidedCount }} / {{ review.items.length }} 条评审项（每条需选择判断与依据）</span>
                <button class="btn btn-primary" :disabled="!allDecided || s.busy" @click="submitAdjudication">
                  <span v-if="s.busy" class="spinner"></span>
                  {{ s.busy ? '正在计算定稿分…' : '提交裁决并定稿' }}
                </button>
              </div>
              <div v-else class="adjudicate-footer">
                <span class="caption">本轮已定稿。可修改左侧方案后提交新一轮，刷新方案实测分与评审分。</span>
              </div>
            </article>
          </template>
        </div>
      </div>
    </section>
  </main>

  <!-- KB modal -->
  <div v-if="showKb" class="modal-mask" @click.self="showKb = false">
    <div class="modal kb-modal">
      <div class="modal-head">
        <div>
          <div class="eyebrow">企业规范库 · RAG 知识源</div>
          <h3>云杉商城数据库规范与事故复盘</h3>
        </div>
        <button class="icon-btn" @click="showKb = false" aria-label="关闭">×</button>
      </div>
      <p class="caption">评审官引用的规范条目均来自以下自编文档；检索层使用 BM25 根据问题匹配相关片段，引用可追溯。</p>
      <div v-if="kbLoading" class="kb-loading">正在加载规范库…</div>
      <div v-else class="kb-doc-list">
        <details v-for="doc in kbDocs" :key="doc.id" class="kb-doc">
          <summary>
            <span class="cite-id">{{ doc.id }}</span>
            <span>{{ doc.title }}</span>
            <span class="caption">{{ doc.sections.length }} 个片段</span>
          </summary>
          <div v-for="sec in doc.sections" :key="sec.id" class="kb-section">
            <h5>{{ sec.id }} · {{ sec.heading }}</h5>
            <p>{{ sec.text }}</p>
          </div>
        </details>
      </div>
    </div>
  </div>

  <transition name="toast">
    <div v-if="toast.show" class="toast" :class="'toast-' + toast.type">{{ toast.message }}</div>
  </transition>
</div>
`;

createApp({
  template: TEMPLATE,
  data() {
    return {
      meta: null,
      fatalError: '',
      page: 'overview',
      state: {
        diagnosis: { meta: null, progress: null, form: { sql_text: '', index_ddl: '', reason: '' }, submission: null, decisions: {}, busy: false },
        concurrency: { meta: null, progress: null, form: { pattern: 'single', deduct_sql: '', max_retries: 3, backoff_ms: 10, reason: '' }, submission: null, decisions: {}, busy: false },
        sharding: { meta: null, progress: null, form: { archive_months: 0, shard_mode: 'none', shard_count: 8, hetero_index: false, read_write_split: false, reason: '' }, submission: null, decisions: {}, busy: false },
      },
      toast: { show: false, message: '', type: 'info' },
      showKb: false,
      kbLoading: false,
      kbDocs: [],
    };
  },
  computed: {
    tm() {
      return this.state[this.page] ? this.state[this.page].meta : null;
    },
    s() {
      return this.state[this.page] || {};
    },
    sub() {
      return this.state[this.page] ? this.state[this.page].submission : null;
    },
    result() {
      return this.sub ? this.sub.result : null;
    },
    review() {
      return this.sub ? this.sub.review : null;
    },
    isFinalized() {
      return !!(this.sub && this.sub.finalized);
    },
    decidedCount() {
      if (!this.review) return 0;
      const decisions = this.state[this.page].decisions;
      return this.review.items.filter((it) => {
        const d = decisions[it.item_id];
        return d && d.decision && d.evidence_id;
      }).length;
    },
    allDecided() {
      return !!this.review && this.decidedCount === this.review.items.length;
    },
    feedbackMap() {
      const map = {};
      if (this.sub && this.sub.adjudication && this.sub.adjudication.feedback) {
        for (const f of this.sub.adjudication.feedback) map[f.item_id] = f;
      }
      return map;
    },
    navTasks() {
      if (!this.meta) return [];
      const shortTitles = {
        diagnosis: '慢 SQL 诊断',
        concurrency: '并发库存扣减',
        sharding: '容量与分片沙盘',
      };
      return TASKS.map((key) => {
        const info = this.meta.tasks[key];
        const prog = this.meta.progress[key] || {};
        return {
          key,
          code: info.code,
          title: info.title,
          shortTitle: shortTitles[key],
          focus: info.focus,
          best: prog.best_score === null || prog.best_score === undefined ? null : prog.best_score,
        };
      });
    },
    overviewTaskCards() {
      if (!this.meta) return [];
      const p = this.meta.progress || {};
      const best = (k) => {
        const v = p[k] ? p[k].best_score : null;
        return v === undefined || v === null ? null : v;
      };
      return [
        {
          key: 'diagnosis',
          code: '01',
          title: '慢 SQL 诊断与索引优化',
          focus: '索引与执行计划',
          desc: '“我的订单”接口 P99 4.8s。提交改写 SQL 与索引 DDL，在 12 万订单 / 24 万明细的真实数据库上校验结果、执行计划、耗时与索引成本。',
          deliver: '决策产出：SQL 改写 + 索引 DDL + 决策理由',
          best: best('diagnosis'),
        },
        {
          key: 'concurrency',
          code: '02',
          title: '秒杀库存扣减的并发方案',
          focus: '事务隔离与并发控制',
          desc: '压测出现超卖与锁冲突。选择并发编排模式、写扣减 SQL、配置重试参数，由真实多线程回放 200 个请求验证一致性、吞吐与稳定性。',
          deliver: '决策产出：事务编排 + 原子扣减 SQL + 重试策略',
          best: best('concurrency'),
        },
        {
          key: 'sharding',
          code: '03',
          title: '大表扩容与分片沙盘',
          focus: '容量规划与架构决策',
          desc: '订单表 12 个月后将达到 1.5 亿行。在归档、分片键、分片数、异构索引、读写分离之间做组合决策，预测 P99、跨分片比例、DDL 与成本。',
          deliver: '决策产出：归档 + 分片/分区 + 路由与读写分离配置',
          best: best('sharding'),
        },
      ];
    },
    schemaSummary() {
      if (!this.tm || !this.tm.schema) return '';
      const parts = [];
      for (const table of ['orders', 'order_items']) {
        const cols = this.tm.schema[table] || [];
        parts.push(table + ':\n  ' + cols.map((c) => c.name + (c.pk ? ' PK' : '')).join(' | '));
      }
      return parts.join('\n\n');
    },
    diagnosisFlagTexts() {
      if (this.page !== 'diagnosis' || !this.result) return [];
      const m = this.result.metrics || {};
      const pf = m.plan_flags || {};
      const flags = m.index_flags || {};
      const texts = [];
      if (pf.scan_orders) texts.push('orders 全表扫描');
      if (pf.scan_items) texts.push('order_items 全表扫描');
      if (pf.temp_order) texts.push('ORDER BY 使用临时 B-Tree 排序');
      if (pf.suboptimal_order_index) texts.push('联合索引列顺序非最优');
      if (flags.low_selectivity_status) texts.push('低选择性 status 单列索引');
      if (flags.too_many) texts.push('新增索引超过企业预算');
      if (flags.redundant) texts.push('存在冗余前缀索引');
      if (flags.wide && flags.wide.length) texts.push('索引列数超过 3 列');
      return texts;
    },
    shardingPartitionHint() {
      const f = this.state.sharding.form;
      return [6, 12].indexOf(Number(f.archive_months)) >= 0 ? Number(f.archive_months) : 24;
    },
    isHashMode() {
      const mode = this.state.sharding.form.shard_mode;
      return mode === 'hash_user' || mode === 'hash_order';
    },
  },
  methods: {
    async api(url, options) {
      const opts = Object.assign({ headers: { 'Content-Type': 'application/json' } }, options || {});
      const res = await fetch(url, opts);
      let data = null;
      try {
        data = await res.json();
      } catch (e) {
        data = null;
      }
      if (!res.ok) {
        let msg = '请求失败（' + res.status + '）';
        if (data && data.detail) {
          if (typeof data.detail === 'string') msg = data.detail;
          else if (Array.isArray(data.detail)) msg = data.detail.map((d) => d.msg || JSON.stringify(d)).join('；');
          else msg = JSON.stringify(data.detail);
        }
        throw new Error(msg);
      }
      return data;
    },
    notify(message, type) {
      this.toast = { show: true, message, type: type || 'info' };
      if (this._toastTimer) clearTimeout(this._toastTimer);
      this._toastTimer = setTimeout(() => {
        this.toast.show = false;
      }, 3600);
    },
    async loadMeta() {
      const m = await this.api('/api/meta');
      this.meta = m;
      TASKS.forEach((t) => {
        if (this.state[t] && m.progress[t]) this.state[t].progress = m.progress[t];
      });
    },
    async refreshProgress() {
      if (!this.meta) return;
      const m = await this.api('/api/meta');
      this.meta = m;
      TASKS.forEach((t) => {
        if (this.state[t] && m.progress[t]) this.state[t].progress = m.progress[t];
      });
    },
    async go(page) {
      this.showKb = false;
      if (this.page === page && page === 'overview') {
        window.scrollTo({ top: 0, behavior: 'smooth' });
        return;
      }
      if (TASKS.indexOf(page) >= 0 && !this.state[page].meta) {
        await this.loadTask(page);
        if (!this.state[page].meta) return;
      }
      this.page = page;
      window.location.hash = page === 'overview' ? '#/' : '#/' + page;
      window.scrollTo({ top: 0, behavior: 'smooth' });
    },
    async loadTask(task) {
      try {
        const data = await this.api('/api/tasks/' + task);
        const st = this.state[task];
        st.meta = data.meta;
        st.progress = data.progress;
        if (data.latest) {
          st.submission = data.latest;
          this.applyPayloadToForm(task, data.latest.payload);
          this.initDecisions(task, data.latest);
        } else {
          this.applyMetaDefaults(task);
          st.submission = null;
          st.decisions = {};
        }
      } catch (e) {
        this.notify(e.message || '工单加载失败', 'error');
      }
    },
    applyMetaDefaults(task) {
      const st = this.state[task];
      const m = st.meta || {};
      if (task === 'diagnosis') {
        st.form = { sql_text: m.initial_sql || '', index_ddl: '', reason: '' };
      } else if (task === 'concurrency') {
        st.form = {
          pattern: m.initial_pattern || 'single',
          deduct_sql: m.initial_sql || '',
          max_retries: 3,
          backoff_ms: 10,
          reason: '',
        };
      } else {
        const init = m.initial_payload || {};
        st.form = {
          archive_months: init.archive_months || 0,
          shard_mode: init.shard_mode || 'none',
          shard_count: init.shard_count || 8,
          hetero_index: !!init.hetero_index,
          read_write_split: !!init.read_write_split,
          reason: '',
        };
      }
    },
    applyPayloadToForm(task, payload) {
      const st = this.state[task];
      const p = payload || {};
      const m = st.meta || {};
      if (task === 'diagnosis') {
        st.form = {
          sql_text: p.sql_text != null ? p.sql_text : (m.initial_sql || ''),
          index_ddl: p.index_ddl || '',
          reason: p.reason || '',
        };
      } else if (task === 'concurrency') {
        st.form = {
          pattern: p.pattern || m.initial_pattern || 'single',
          deduct_sql: p.deduct_sql != null ? p.deduct_sql : (m.initial_sql || ''),
          max_retries: p.max_retries != null ? p.max_retries : 3,
          backoff_ms: p.backoff_ms != null ? p.backoff_ms : 10,
          reason: p.reason || '',
        };
      } else {
        const init = m.initial_payload || {};
        st.form = {
          archive_months: p.archive_months != null ? p.archive_months : (init.archive_months || 0),
          shard_mode: p.shard_mode || init.shard_mode || 'none',
          shard_count: p.shard_count != null ? p.shard_count : (init.shard_count || 8),
          hetero_index: p.hetero_index != null ? !!p.hetero_index : !!init.hetero_index,
          read_write_split: p.read_write_split != null ? !!p.read_write_split : !!init.read_write_split,
          reason: p.reason || '',
        };
      }
    },
    initDecisions(task, submission) {
      const map = {};
      if (submission && submission.review && submission.review.items) {
        const fb = {};
        if (submission.adjudication && submission.adjudication.feedback) {
          for (const f of submission.adjudication.feedback) fb[f.item_id] = f;
        }
        for (const it of submission.review.items) {
          const f = fb[it.item_id];
          map[it.item_id] = f
            ? { decision: f.decision, evidence_id: f.evidence_id, note: f.note || '' }
            : { decision: '', evidence_id: '', note: '' };
        }
      }
      this.state[task].decisions = map;
    },
    buildPayload(task) {
      const f = this.state[task].form;
      if (task === 'diagnosis') {
        return {
          sql_text: (f.sql_text || '').trim(),
          index_ddl: (f.index_ddl || '').trim(),
          reason: (f.reason || '').trim(),
        };
      }
      if (task === 'concurrency') {
        const retries = Number(f.max_retries);
        const backoff = Number(f.backoff_ms);
        return {
          pattern: f.pattern,
          deduct_sql: (f.deduct_sql || '').trim(),
          max_retries: isNaN(retries) ? 0 : retries,
          backoff_ms: isNaN(backoff) ? 0 : backoff,
          reason: (f.reason || '').trim(),
        };
      }
      return {
        archive_months: Number(f.archive_months) || 0,
        shard_mode: f.shard_mode,
        shard_count: Number(f.shard_count) || 8,
        hetero_index: !!f.hetero_index,
        read_write_split: !!f.read_write_split,
        reason: (f.reason || '').trim(),
      };
    },
    async submitTask() {
      const task = this.page;
      const st = this.state[task];
      if (st.busy) return;
      const payload = this.buildPayload(task);
      if (!payload.reason) {
        this.notify('请填写决策理由后再提交。', 'error');
        return;
      }
      if (task === 'diagnosis' && !payload.sql_text) {
        this.notify('请填写改写后的 SQL。', 'error');
        return;
      }
      if (task === 'concurrency' && !payload.deduct_sql) {
        this.notify('请填写库存扣减 SQL。', 'error');
        return;
      }
      st.busy = true;
      try {
        const sub = await this.api('/api/tasks/' + task + '/submit', { method: 'POST', body: JSON.stringify(payload) });
        st.submission = sub;
        st.decisions = {};
        await this.refreshProgress();
        this.notify('方案已真实执行，实测分 ' + sub.base_score.toFixed(1) + '。', 'success');
      } catch (e) {
        this.notify(e.message || '提交失败', 'error');
      } finally {
        st.busy = false;
      }
    },
    async requestReview() {
      const task = this.page;
      const st = this.state[task];
      if (st.busy || !st.submission) return;
      st.busy = true;
      try {
        const data = await this.api('/api/submissions/' + st.submission.submission_id + '/review', { method: 'POST', body: '{}' });
        st.submission = Object.assign({}, st.submission, { review: data.review });
        this.initDecisions(task, st.submission);
        this.notify('AI 评审单已生成，请用实测证据逐条裁决。', 'success');
      } catch (e) {
        this.notify(e.message || '评审生成失败', 'error');
      } finally {
        st.busy = false;
      }
    },
    setDecision(itemId, decision) {
      const st = this.state[this.page];
      if (!st.decisions[itemId]) st.decisions[itemId] = { decision: '', evidence_id: '', note: '' };
      st.decisions[itemId].decision = decision;
    },
    async submitAdjudication() {
      const task = this.page;
      const st = this.state[task];
      if (st.busy) return;
      if (!this.allDecided) {
        this.notify('请为每条评审项选择“采纳 / 驳回”并选出判断依据。', 'error');
        return;
      }
      const decisions = this.review.items.map((it) => {
        const d = st.decisions[it.item_id] || {};
        return { item_id: it.item_id, decision: d.decision, evidence_id: d.evidence_id, note: d.note || '' };
      });
      st.busy = true;
      try {
        const sub = await this.api('/api/submissions/' + st.submission.submission_id + '/adjudicate', {
          method: 'POST',
          body: JSON.stringify({ decisions }),
        });
        st.submission = sub;
        await this.refreshProgress();
        this.notify('已定稿：方案实测分 ' + sub.base_score.toFixed(1) + '，评审分 ' + sub.review_score.toFixed(1) + '，定稿分 ' + sub.final_score.toFixed(1) + '。', 'success');
      } catch (e) {
        this.notify(e.message || '定稿失败', 'error');
      } finally {
        st.busy = false;
      }
    },
    async openKb() {
      this.showKb = true;
      if (this.kbDocs.length) return;
      this.kbLoading = true;
      try {
        const data = await this.api('/api/kb');
        this.kbDocs = data.docs || [];
      } catch (e) {
        this.notify(e.message || '知识库加载失败', 'error');
      } finally {
        this.kbLoading = false;
      }
    },
    ringStyle(score) {
      const v = Math.max(0, Math.min(100, Number(score) || 0));
      return { '--p': v };
    },
    toneClass(score) {
      const v = Number(score) || 0;
      if (v >= 85) return 'good';
      if (v >= 60) return 'ok';
      return 'bad';
    },
    barPct(b) {
      if (!b || !b.max) return 0;
      return Math.max(0, Math.min(100, Math.round((Number(b.score) / Number(b.max)) * 100)));
    },
    fmtScore(s) {
      const v = Number(s);
      return isNaN(v) ? '--' : v.toFixed(1);
    },
    fmtNum(n) {
      if (n === null || n === undefined) return '--';
      return Number(n).toLocaleString('en-US');
    },
    fmtRows(n) {
      const v = Number(n) || 0;
      if (v >= 100000000) return (v / 100000000).toFixed(2) + ' 亿';
      if (v >= 10000) return Math.round(v / 10000) + ' 万';
      return v.toLocaleString('en-US');
    },
    linesText(arr) {
      return (arr || []).join('\n');
    },
    archiveLabel(v) {
      const map = { 0: '不归档', 6: '保留近 6 个月', 12: '保留近 12 个月', 24: '保留近 24 个月' };
      return map[Number(v)] || '不归档';
    },
    shardModeLabel(v) {
      const map = {
        none: '不分片',
        hash_user: '按 user_id 哈希分片',
        hash_order: '按 order_id 哈希分片',
        time_month: '按 created_at 月分区',
      };
      return map[v] || v;
    },
  },
  async mounted() {
    try {
      await this.loadMeta();
      const hash = (window.location.hash || '').replace(/^#\/?/, '');
      if (TASKS.indexOf(hash) >= 0) {
        await this.loadTask(hash);
        if (this.state[hash].meta) this.page = hash;
      }
    } catch (e) {
      this.fatalError = '加载失败：' + (e.message || '请确认后端服务已启动');
    }
  },
}).mount('#app');
