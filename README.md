# 记忆回响 · 电商客服 Agent

> 大工黑客松 S2 · 七牛云赛道 · Challenge 04
> 一个会越用越懂你的客服 Agent：客服改一次回复，话术与口径从此统一。

## 这是什么

面向电商客服的「反馈记忆」Agent：客服把顾客咨询交给 Agent，Agent 查订单/物流/产品/政策、检索团队记忆、生成回复草稿；客服采纳或**编辑修正**草稿后，系统把修改提炼为**话术偏好与业务口径**，后续同类咨询自动按偏好回复。核心卖点是 **「改一次，全员统一」**——团队口径一变，所有客服的后续草稿自动跟上。

## 核心设计（答辩重点）

- **双角色分离**：长期记忆只记"客服/团队"的偏好与口径；顾客的订单、物流、历史咨询只作为当轮工具上下文，不沉淀为长期偏好。
- **记忆生命周期**：捕获 → 提炼 → 去重合并 → 存储 → 检索 → 注入 → 校验 → **待淘汰 → 恢复/废弃 → 遗忘（快照存档）**。
- **人机协同**：Agent 只拟稿，客服审阅、采纳或编辑后发出；「采纳 = 正例、编辑 = 修正信号、差评 = 降权」。
- **口径唯一**：团队更新发货时效口径时，旧的时效规则自动废弃，避免模型两头参考。
- **可回滚**：每次废弃/删除/恢复前自动生成**版本快照**，可回溯记忆演进历史。

## 已实现功能

- 轻量 Agent 主循环：理解咨询 → 工具上下文（订单/物流/产品/政策）→ 记忆检索 → 拟稿 → 校验；
- 记忆模块：SQLite 存储 + 本地向量检索 + 混合打分 + 反馈提炼（提炼/去重合并/版本更新）；
- **多轮会话**：`run_message` 保存会话与消息，跨轮复用订单号与对话上下文；
- 记忆生命周期管理：待淘汰（pending）/ 恢复 / 手动废弃 / 置信度衰减，操作前自动存版本快照；
- 遗忘策略：30 天未使用且 0 命中的记忆进入待淘汰，待淘汰超期自动废弃（禁忌词永不自动遗忘）；
- 双角色记忆分离：客服偏好进长期记忆，顾客信息只走工具临时上下文；
- 禁忌词强拦截（taboo 全量注入 + 校验层，永不截断）；
- 反馈通道：编辑修正（diff 提炼）、一键采纳（强化）、差评降权（置信度参与检索）；
- 多客服隔离：团队共享口径不会被单个客服的编辑静默改写，改动派生为个人版本；
- 离线规则模式：无网络也能跑通完整演示（`--online` 切真实 API）；
- 评测脚本：多场景评测案例集 + 开/关记忆对照实验 + 指标报告（空数据显示「—」而非满分）；
- 学习报告：一键生成记忆学习情况 + 顾客反馈报告（可下载，标注运行口径）；
- 客服工作台：Streamlit Web 界面（拟稿 / 记忆卡片 / 采纳 / 编辑 / 会话 / 记忆生命周期 / 仪表盘）；
- 回归测试：**138 项** pytest 用例（见下方「回归测试」）。

## 快速开始

**最简单的方式：双击 `启动黑客松工具.bat`**，按菜单选择即可（自动检查环境、自动生成数据）。

也可以手动执行：

```bash
# 1. 配置密钥（复制 .env.example 为 .env 并填入）
# 2. 安装依赖
pip install -r requirements.txt

# 3. 生成模拟数据
python scripts/seed_data.py

# 4. 三幕演示（默认离线）
python scripts/demo.py

# 使用真实 API（需 .env 已配置）
python scripts/demo.py --online

# 5. 评测（生成 data/eval_report.json）
python scripts/evaluate.py

# 6. 回归测试（138 项）
pip install -r requirements-dev.txt
python -m pytest tests/ -q

# 7. 客服工作台（浏览器打开 http://localhost:8501）
python -m streamlit run app/ui.py
```

工作台启动后，左侧可切换客服身份与离线/在线模式，页签为：客服工作台、记忆库、记忆仪表盘。
> 手动运行 Streamlit 时首次可能提示输入邮箱（欢迎页），直接回车跳过即可；用启动器启动会自动打开浏览器。

## 项目结构

```text
app/
  config.py       # .env 配置加载（不打印密钥；数值项解析容错）
  db.py           # SQLite 建表与连接（memories / feedback_log / sessions / versions）
  httpclient.py   # 极简 OpenAI 兼容 HTTP 客户端（标准库 urllib）
  llm.py          # LLM 客户端（OpenAI 兼容接口 + 离线规则 stub + usage 统计）
  embeddings.py   # 向量化（API 优先，本地 bigram 兜底；合并阈值随向量空间切换）
  textutil.py     # 引号提取 / 归一化 / 余弦相似度 / 探针词 / 禁忌短语兜底
  tools.py        # 工具注册表：订单/物流/产品/政策/顾客历史 + 意图识别
  memory.py       # 记忆模块：存储/检索/注入/反馈提炼/预算截断/生命周期/遗忘策略/版本快照
  session.py      # 多轮会话存储：会话、消息与跨轮临时上下文
  verify.py       # 校验：禁忌词拦截 + 记忆应用判定（按记忆 id 回传）
  agent.py        # Agent 主循环 run_ticket / run_message / on_feedback / on_rating / adopt
  report.py       # 学习报告生成（Markdown，标注运行口径）
  ui.py           # 客服工作台 Web 界面（Streamlit）
scripts/
  seed_data.py    # 生成模拟数据（data/*.json）
  demo.py         # 三幕演示（冷启动 → 复用 → 口径进化）
  evaluate.py     # 多场景评测 + 对照实验 + 指标报告
  eval_cases.py   # 评测案例集：旧 5 轮基线 + 多场景案例
  teach_cases.py  # 6 组教学场景测试集 → 测试报告.md
  test_online.py  # 在线连通性测试（列模型/对话/向量）
tests/            # pytest 回归用例（138 项，见下）
data/             # 模拟数据与记忆库（生成物，不入库）
```

## 回归测试（138 项）

```bash
pip install -r requirements-dev.txt
python -m pytest tests/ -q
```

覆盖分类：

- `test_feedback_loop.py` 反馈闭环（编辑修正/采纳强化/差评降权）
- `test_verify.py` 在线 LLM 校验分支、按 id 回填、幻觉 id 容忍
- `test_memory.py` / `test_memory_sharing.py` / `test_memory_budget.py` 检索、共享语义、预算截断
- `test_memory_version.py` 版本快照与回滚
- `test_forgetting.py` 遗忘策略（陈旧记忆待淘汰/废弃/降权、禁忌词保护、恢复）
- `test_session.py` 多轮会话存取
- `test_memory_explain.py` 召回解释（`_retrieval_reason`）
- `test_memory_refusal.py` 意图拒用降权
- `test_candidate_review.py` / `test_eval_cases.py` 候选审阅与评测案例
- `test_metrics.py` 指标空值语义（空数据不给满分）
- `test_tool_routing.py` 工具意图路由
- `test_ui_safety.py` XSS 转义源码扫描、无 emoji、reduced-motion、焦点环
- `test_ui_flow.py` Streamlit AppTest 真跑脚本（锁住评分可达性等运行时行为）

## 配置项（.env）

| 变量 | 说明 |
|---|---|
| `API_KEY` / `API_BASE_URL` | OpenAI 兼容接口密钥与地址 |
| `MAIN_MODEL` / `EXTRACT_MODEL` | 主流程模型 / 记忆提炼模型（当前已验证：deepseek/deepseek-v4-flash-20260731） |
| `EMBEDDING_MODEL` | 向量模型 |
| `MEMORY_TOP_K` | 每轮注入的记忆条数上限（不含禁忌词） |
| `MEMORY_TOKEN_BUDGET` | 记忆区块 token 预算，超出按分数丢弃低分记忆（禁忌词永不截断）；设 `0` 不限制 |
| `OFFLINE` | 设为 `true` 完全离线运行 |
| `LOG_LEVEL` | 日志级别，默认 `WARNING`；排查在线降级时设 `INFO` / `DEBUG` |

> 注：当前网关不支持模型列表与向量接口，embedding 会自动回退到本地向量；在线推理模型偶尔会因"思考"占满 token 返回空内容，客户端已做自动重试与容错。

## 评测口径（重要）

离线模式的草稿与校验都由 `app/llm.py` 的内置规则生成，指标只反映**记忆存取链路是否连通**，
不代表模型能力。评测报告、仪表盘、学习报告均会标注「离线规则基线」。
要衡量真实模型表现，请用 `python scripts/evaluate.py --online`。

指标中的 `—` / `不适用`表示该项本次无数据（例如本轮没沉淀记忆、没跑对照组），
不是 0 也不是满分。

## 设计文档

- [电商客服_设计方案.md](电商客服_设计方案.md)（主方案）
- [反馈记忆Agent_设计方案.md](反馈记忆Agent_设计方案.md)（周报备选方案）

## 路线图

- [x] 骨架：Agent 主循环 / 工具 / LLM 客户端 / 记忆闭环 v0
- [x] 在线模式调通（真实 API 拟稿 + 提炼 + 校验 + 空内容容错）
- [x] 评测脚本与对照实验（多场景评测案例 + 指标报告）
- [x] 客服工作台 Web 界面（Streamlit：拟稿/记忆卡片/采纳/编辑/记忆库）
- [x] 记忆仪表盘（评测指标 + 逐轮成本趋势 + 实时记忆库）
- [x] 反馈闭环打通：校验按 id 回传、置信度参与检索、评分真正影响行为
- [x] 多客服共享语义：团队口径不被个人编辑覆盖（派生个人版本）
- [x] 指标口径诚实化：空数据显示「—」而非满分，离线结果标注为规则基线
- [x] 回归测试与安全加固（pytest 138 项 / HTML 转义 / 批量写入事务）
- [x] UI 重构为 Data-Dense Dashboard（SVG 图标 / 状态栏 / 记忆库筛选）
- [x] 遗忘策略与生命周期（30 天未使用降权/淘汰，禁忌词永不自动遗忘；待淘汰可恢复/废弃）
- [x] 版本快照与回滚（废弃/删除/恢复前自动存档，可追溯记忆演进）
- [x] 多轮会话（会话存储 / 跨轮订单号复用 / 对话上下文）
- [ ] 在线评测样本集（`evaluate.py --online` 目前只在离线跑过）
