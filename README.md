# 云杉商城 · 大促数据库实训台

《数据库原理与应用》课程大作业：面向电商大促场景的数据库学习与决策训练网站。

学习者以“新入职 DBA”身份处理三张真实工单，每张工单都要求提交**可执行方案**（SQL / 索引 DDL / 事务编排 / 分片配置 + 理由），由真实数据库执行、并发回放或容量沙盘给出量化反馈，再送交 **AI 变更评审官**（规则引擎 + RAG 知识库 + 可选大模型润色）逐条裁决定稿。

## 三个核心功能 + 大模型功能

| 模块 | 企业场景 | 决策产出 | 验证方式 |
|---|---|---|---|
| 工单 01 慢 SQL 诊断与索引优化 | “我的订单”接口 P99 4.8s | 改写 SQL + 索引 DDL + 理由 | 真实 SQLite（12 万订单 / 约 24 万明细）：建索引、`EXPLAIN QUERY PLAN`、4 组隐藏参数结果比对、计时、成本评分 |
| 工单 02 秒杀库存扣减 | 压测出现超卖与锁冲突 | 并发编排模式 + 扣减 SQL + 重试参数 + 理由 | 真实多线程（200 请求 / 32 线程 / SQLite WAL）回放，统计超卖、锁冲突、重试、吞吐、P95 |
| 工单 03 大表扩容与分片沙盘 | 订单表 8000 万行 → 12 个月后 1.5 亿行 | 归档窗口 + 分片/分区策略 + 分片数 + 异构索引/读写分离 + 理由 | 确定性容量模型预测 P99、跨分片比例、DDL 时长、资源成本与运维风险 |
| AI 变更评审官（大模型功能） | 变更评审制度 | 逐条“采纳 / 驳回”并选证据 | 规则引擎生成确定性风险项 + RAG 检索企业规范引用 + 固定混入需核验的可疑建议；裁判计分并影响定稿分 |

定稿分 = 方案实测分 × 80% + 评审质控分 × 20%。每条评审项判断正确得 60%，证据正确得 40%。

## 快速启动

环境：Python 3.10+（Windows / macOS / Linux 均可，无需 MySQL、无需 Node 构建）。

```bash
pip install -r requirements.txt
python run.py
```

- Windows 可直接双击 `start.bat`，Linux/macOS 可执行 `bash start.sh`。
- 启动后访问：<http://127.0.0.1:8000>
- 首次启动会自动生成 SQLite 种子数据（`data/training.db`），约需 2~5 秒；后续启动直接复用。
- 自定义端口：`python run.py --port 9000`（或设置环境变量 `PORT`）。

### 公网可访问地址（作业提交）

本项目是标准 FastAPI 应用，已附带 `Dockerfile`、`Procfile` 与 `render.yaml`，可直接部署到任意支持 Python / Docker 的托管平台（Render、Railway、Zeabur、Hugging Face Spaces、云服务器等）：

1. 推送整个项目到 GitHub（`.env` 已被 `.gitignore` 忽略，不会泄露 Key）；
2. 平台选择 Python 或 Docker 环境：
   - Python：构建 `pip install -r requirements.txt`，启动 `python run.py`；
   - Docker：使用仓库内 `Dockerfile`；
   - Render 可直接用 Blueprint 识别 `render.yaml`；
3. 在平台的环境变量中配置 `LLM_API_KEY`（必填才能启用 DeepSeek 评审）、`LLM_BASE_URL=https://api.deepseek.com/v1`、`LLM_MODEL=deepseek-chat`；
4. `PORT` 由平台注入时 `run.py` 会自动读取；`data/` 可写即可，首次启动自动生成训练数据库（约 2~5 秒）与作答记录。

注意：免费托管实例通常有冷启动（休眠后首次访问需等待）且磁盘为临时存储（重启后作答记录重置，不影响功能演示）。

**临时快速暴露（零成本、无需注册，适合截图与演示）**：保持本机 `python run.py` 运行，另开终端安装 Cloudflare Tunnel 后执行：

```bash
winget install --id Cloudflare.cloudflared
cloudflared tunnel --url http://127.0.0.1:8000
```

终端会输出一个 `https://xxxx.trycloudflare.com` 地址即可访问。缺点是每次重启地址变化、且必须保持你的电脑开机——正式批改建议使用托管平台或云服务器。

## 大模型配置（正式演示建议配置）

未配置任何 API Key 时，网站使用**本地规则评审模板 + RAG 检索引用**作为离线回退，三个工单、AI 评审、裁决计分均可完整运行，便于无网 / 无 Key 环境下先跑通。

> 作业评分关注“大模型功能集成的实质性”，正式提交与演示时**建议配置真实大模型 API Key**（例如 DeepSeek、通义千问或 OpenAI），让评审意见由大模型基于 RAG 检索片段润色生成；规则引擎、知识库引用与评分逻辑保持不变。配置后页面右上角 / 侧边栏会显示 `LLM 评审（模型名）+ RAG 检索`。

如需接入真实大模型（兼容 OpenAI Chat Completions 协议）：

```bash
cp .env.example .env
# 编辑 .env：
# LLM_API_KEY=sk-xxxxxxxx
# LLM_BASE_URL=https://api.deepseek.com/v1
# LLM_MODEL=deepseek-chat
```

也支持通义千问兼容模式、OpenAI 等。配置后：大模型仅对**已确认的有效风险项**做措辞润色并生成评审摘要；风险项的 ground truth、可疑建议、引用片段与最终评分仍由确定性规则引擎与 RAG 检索产生，防止模型幻觉影响公平性。若模型调用失败会自动回退本地评审。

## 评分与防作弊设计

- **真实执行，不预设答案**：工单 01 真实建索引/执行/计时/删除临时索引；工单 02 真实多线程并发回放；工单 03 公开确定性容量模型。
- **防止暴力建索引**：索引维护成本占 15 分；为低选择性列 `status` 单独建索引、超 2 个新索引、冗余前缀索引、索引超过 3 列都会扣分，并触发总分封顶 78。
- **并发底线**：一旦超卖或库存账实不一致，一致性分归零；未售罄总分封顶 75。
- **SLA 硬约束**：工单 03 任一在线链路未达标，总分封顶 78。
- **AI 评审实质性**：不进入评审无法定稿；评审单固定包含规则引擎确认的风险项与 1 条需要核验的可疑建议；盲从（全部采纳）或乱驳回都会在评审分上直接体现；引用可展开查看知识库原文。

## AI 评审工作流

1. 学习者方案在真实引擎上执行，得到实测指标与确定性风险项；
2. 规则引擎按工单生成「有效风险项」（基于真实执行结果）与 1 条「可疑建议」（如低选择性单列索引、去掉库存条件、按 order_id 分片等）；
3. 检索层在自编企业规范库（7 篇文档 / 32 个片段，`app/ai/kb/`）上用 BM25 检索相关片段作为引用；
4. 可选：大模型对有效风险项做中文措辞润色与摘要；
5. 前端展示结构化评审单，学习者逐条选择采纳/驳回 + 证据 + 补充理由；
6. 后端按预先保存的 ground truth 计算评审质控分与定稿分，并展示解析。

## 目录结构

```
app/
  main.py            FastAPI 接口与静态资源服务
  db.py              训练库种子数据（orders / order_items / users / products）
  store.py           提交记录与进度存储（data/app_state.db）
  config.py          路径、评测常量、LLM 配置
  tasks/
    diagnosis.py     工单 01 慢 SQL 诊断评测
    concurrency.py   工单 02 并发库存扣减回放
    sharding.py      工单 03 容量与分片沙盘
  ai/
    knowledge.py     BM25 知识库检索
    llm.py           OpenAI 兼容大模型调用（可选）
    reviewer.py      AI 评审官：规则引擎 + RAG + 可疑建议 + 裁决计分
    kb/              自编企业规范与事故复盘（7 篇 Markdown）
web/
  index.html         页面入口
  app.js             Vue 3 单页应用（本地 Vue，无构建步骤）
  styles.css         界面样式
  vendor/            本地 Vue 3 运行时
run.py               启动入口
requirements.txt     依赖（fastapi、uvicorn）
start.bat / start.sh 启动脚本
data/                自动生成的 SQLite 数据库（可删除重置）
```

## 重置数据

- 重置全部作答记录：停止服务后删除 `data/app_state.db`。
- 重置训练数据库（重新生成种子数据）：删除 `data/training.db` 后重启。
- 两库分离，删除作答记录不影响训练数据。

## 接口概览

- `GET /api/meta`：站点信息、数据集规模、LLM 状态、知识库统计、进度。
- `GET /api/tasks/{task}`：工单元信息与最近一次提交。
- `POST /api/tasks/{task}/submit`：提交方案并执行真实评测。
- `POST /api/submissions/{id}/review`：生成 AI 评审单。
- `POST /api/submissions/{id}/adjudicate`：提交逐条裁决并定稿。
- `GET /api/kb`：查看企业规范库全文。
