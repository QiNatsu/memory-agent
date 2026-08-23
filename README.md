# 记忆回响 · 电商客服 Agent

> 大工黑客松 S2 · 七牛云赛道 · Challenge 04
> 一个会越用越懂你的客服 Agent：客服改一次回复，话术与口径从此统一。

## 已实现（当前骨架 v0.1）

- 轻量 Agent 主循环：理解咨询 → 工具上下文（订单/物流/产品/政策）→ 记忆检索 → 拟稿 → 校验；
- 记忆模块：SQLite 存储 + 本地向量检索 + 混合打分 + 反馈提炼（提炼/去重合并/版本更新）；
- 双角色记忆分离：客服偏好进长期记忆，顾客信息只走工具临时上下文；
- 禁忌词强拦截（taboo 全量注入 + 校验层）；
- 反馈通道：编辑修正（diff 提炼）、一键采纳（强化）、口径更新（版本+1）；
- 离线规则模式：无网络也能跑通完整演示（`--online` 切真实 API）。
- 评测脚本：5 轮固定评测 + 开/关记忆对照实验 + 指标报告；
- 客服工作台：Streamlit Web 界面（拟稿 / 记忆卡片 / 采纳 / 编辑 / 记忆库 / 仪表盘）；
- 在线模式：真实模型拟稿、提炼、校验（已用 DeepSeek 模型验证）。
- 顾客评分：1-5 星决定记忆强化程度，评分会真正改变后续检索（低置信度记忆退出注入）；
- 学习报告：一键生成记忆学习情况 + 顾客反馈报告（可下载，标注运行口径）；
- 多客服隔离：团队共享口径不会被单个客服的编辑静默改写，改动派生为个人版本；
- 注入预算：记忆区块按 token 预算截断，禁忌词永不截断；
- 回归测试：73 项 pytest 用例覆盖闭环、共享语义、预算、指标口径与 HTML 转义。

## 快速开始

**最简单的方式：双击 `启动黑客松工具.bat`**，按菜单选择即可（自动检查环境、自动生成数据）。

也可以手动执行：

```bash
# 1. 配置密钥（复制 .env.example 为 .env 并填入）
# 2. 生成模拟数据
python scripts/seed_data.py

# 3. 三幕演示（默认离线）
python scripts/demo.py

# 使用真实 API（需 .env 已配置）
python scripts/demo.py --online

# 4. 评测（生成 data/eval_report.json）
python scripts/evaluate.py

# 5. 客服工作台（浏览器打开 http://localhost:8501）
python -m streamlit run app/ui.py
```

工作台启动后，左侧可切换客服身份与离线/在线模式，三个页签分别为：客服工作台、记忆库、记忆仪表盘。
> 手动运行 Streamlit 时首次可能提示输入邮箱（欢迎页），直接回车跳过即可；用启动器启动会自动打开浏览器。

## 项目结构

```text
app/
  config.py       # .env 配置加载（不打印密钥；数值项解析容错）
  db.py           # SQLite 建表与连接（memories / feedback_log）
  httpclient.py   # 极简 OpenAI 兼容 HTTP 客户端（标准库 urllib）
  llm.py          # LLM 客户端（OpenAI 兼容接口 + 离线规则 stub + usage 统计）
  embeddings.py   # 向量化（API 优先，本地 bigram 兜底；合并阈值随向量空间切换）
  textutil.py     # 引号提取 / 归一化 / 余弦相似度 / 探针词 / 禁忌短语兜底
  tools.py        # 工具注册表：订单/物流/产品/政策/顾客历史 + 意图识别
  memory.py       # 记忆模块：存储/检索/注入/反馈提炼/预算截断
  verify.py       # 校验：禁忌词拦截 + 记忆应用判定（按记忆 id 回传）
  agent.py        # Agent 主循环 run_ticket / on_feedback / on_rating / adopt
  report.py       # 学习报告生成（Markdown，标注运行口径）
  ui.py           # 客服工作台 Web 界面（Streamlit）
scripts/
  seed_data.py    # 生成模拟数据（data/*.json）
  demo.py         # 三幕演示（冷启动 → 复用 → 口径进化）
  evaluate.py     # 5 轮评测 + 对照实验 + 指标报告
  teach_cases.py  # 6 组教学场景测试集 → 测试报告.md
  test_online.py  # 在线连通性测试（列模型/对话/向量）
tests/            # pytest 回归用例（覆盖闭环/共享/预算/指标/转义）
data/             # 模拟数据与记忆库（生成物，不入库）
```

## 回归测试

```bash
pip install -r requirements-dev.txt
python -m pytest tests/ -q
```

覆盖 demo 与 teach_cases 走不到的路径：在线 LLM 校验分支、按 id 回填强化、
团队口径不被个人编辑覆盖、注入预算截断、指标空值语义、HTML 转义。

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

> 注：当前网关不支持模型列表与向量接口，embedding 会自动回退到本地向量；在线推理模型偶尔会因“思考”占满 token 返回空内容，客户端已做自动重试与容错。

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
- [x] 评测脚本与对照实验（5 轮固定评测 + 指标报告）
- [x] 客服工作台 Web 界面（Streamlit：拟稿/记忆卡片/采纳/编辑/记忆库）
- [x] 记忆仪表盘（评测指标 + 逐轮成本趋势 + 实时记忆库）
- [x] 反馈闭环打通：校验按 id 回传、置信度参与检索、评分真正影响行为
- [x] 多客服共享语义：团队口径不被个人编辑覆盖（派生个人版本）
- [x] 指标口径诚实化：空数据显示「—」而非满分，离线结果标注为规则基线
- [x] 回归测试与安全加固（pytest 89 项 / HTML 转义 / 批量写入事务）
- [x] UI 重构为 Data-Dense Dashboard（SVG 图标 / 状态栏 / 记忆库筛选）
- [ ] 冲突版本历史与回滚（旧版本存档，当前为最新反馈胜出 + 同主题口径唯一）
- [ ] 遗忘策略定时任务（30 天未使用降权/淘汰，`last_used_at` 数据已就绪）
- [ ] 在线评测样本集（`evaluate.py --online` 目前只在离线跑过）
