# 记忆回响 · 电商客服反馈记忆 Agent

> DUT Hackathon S2 · 七牛云赛道 · Challenge 04
>
> 公开仓库：[https://github.com/QiNatsu/memory-agent](https://github.com/QiNatsu/memory-agent)

## 一页项目简介

「记忆回响」是一个面向电商客服场景的反馈记忆 Agent。它不只是根据顾客问题生成客服回复，而是会从客服的采纳、编辑和评分中持续学习团队口径与个人话术偏好，让同类问题在后续对话中自动复用正确经验。

项目解决的核心问题是：电商客服团队中，发货时效、退换货政策、投诉补偿话术等信息经常变化，传统客服机器人容易沿用旧口径；而人工培训又慢、难统一。记忆回响把“客服改过的一次回复”转化为可审核、可解释、可回滚、可遗忘的长期记忆，实现“改一次，后续自动跟上”。

当前系统已实现一个完整的客服记忆工作台：客服输入顾客消息后，Agent 会识别意图，查询订单、物流、商品、政策和顾客历史，检索相关记忆，生成回复草稿，并给出校验报告。客服可以一键采纳、编辑后采纳、拒用不合适的记忆、提交顾客评分；系统会把编辑内容提炼为候选记忆，经审核后进入正式记忆库。

为了便于评委复现，项目提供离线规则模式，无需 API Key 即可跑通完整演示、评测和 Web 工作台；如果配置 OpenAI 兼容接口，也可以切换到在线模型模式。

## 提交材料清单

| 材料 | 状态 | 说明 |
|---|---:|---|
| 公开代码仓库 | 已准备 | [QiNatsu/memory-agent](https://github.com/QiNatsu/memory-agent)，提交前请再次确认仓库为 Public |
| Demo 演示视频 | 待补充链接 | 视频为必交项；上传后建议把链接替换到本行 |
| 一页项目简介 | 已包含 | 见上方「一页项目简介」 |
| README 与复现说明 | 已包含 | 见下方「快速开始」「运行部署」「环境配置」 |
| 敏感信息检查 | 已处理 | `.env`、数据库与评测生成物均被 `.gitignore` 排除 |

## 核心亮点

- 反馈记忆闭环：客服采纳、编辑、拒用、评分都会影响后续记忆使用。
- 多轮会话：支持跨轮上下文与订单号复用，贴近真实客服对话。
- 候选审核：编辑提炼出的记忆先进入候选池，审核通过后才沉淀为正式记忆。
- 召回解释：每条参考记忆都有召回原因，说明为什么被注入本轮回复。
- 版本历史与回滚：记忆更新、废弃、恢复前自动保存快照，可追溯演进。
- 生命周期管理：长期未使用记忆进入待淘汰状态，可恢复或废弃；禁忌词永不自动遗忘。
- 隐私脱敏：长期记忆和候选记忆会自动脱敏手机号、邮箱、身份证号、订单号和详细地址。
- 离线可复现：无网络、无密钥也能运行 Demo、评测和 Streamlit 工作台。

## 快速开始

推荐方式：双击 `启动黑客松工具.bat`，按菜单选择「启动客服工作台」「运行三幕演示」或「运行评测」。

也可以手动运行：

```bash
# 1. 安装依赖
pip install -r requirements.txt

# 2. 生成模拟数据
python scripts/seed_data.py

# 3. 启动客服工作台
python -m streamlit run app/ui.py --server.port 8501 --server.headless true
```

打开浏览器访问：

```text
http://localhost:8501
```

工作台包含三个页签：

- 客服工作台：输入顾客消息、生成草稿、采纳或编辑、提交评分。
- 记忆库：审核候选记忆、筛选正式记忆、查看版本历史并回滚。
- 记忆仪表盘：查看评测指标、顾客反馈、生命周期和学习报告。

## Demo 演示

命令行三幕演示：

```bash
python scripts/demo.py
```

在线模型演示：

```bash
python scripts/demo.py --online
```

演示建议录制流程：

1. 冷启动：顾客询问物流，Agent 在没有记忆时生成基础回复。
2. 客服纠正：客服把回复改成团队新口径，系统提炼候选记忆。
3. 复用进化：后续同类问题自动召回新口径，并展示召回原因与校验结果。

Demo 视频链接：

```text
待补充：上传视频后，将链接写在这里或在比赛提交表单中填写。
```

## 评测结果

最近本地验证：

```bash
python -m pytest
# 145 passed

python scripts/evaluate.py
# 默认 realistic 案例集，生成 data/eval_report.json
```

默认 realistic 案例集覆盖：

- 7 个真实客服场景案例
- 8 轮对话
- 5 类意图：物流、退款、投诉、商品、价格
- 1 个多轮案例

评测脚本会同时输出开记忆与关记忆对照组，并生成仪表盘可读取的 `data/eval_report.json`。该文件是本地生成物，不提交到仓库。

## 运行部署

### 环境要求

- Python 3.10+
- Windows / macOS / Linux 均可运行
- 离线规则模式无需 API Key
- 在线模型模式需要 OpenAI 兼容 API 配置

### 安装依赖

```bash
pip install -r requirements.txt
```

开发和测试依赖：

```bash
pip install -r requirements-dev.txt
```

### 配置环境变量

复制 `.env.example` 为 `.env`：

```bash
cp .env.example .env
```

Windows PowerShell 可使用：

```powershell
Copy-Item .env.example .env
```

常用配置：

| 变量 | 说明 |
|---|---|
| `API_KEY` | OpenAI 兼容接口密钥，离线模式可不填 |
| `API_BASE_URL` | OpenAI 兼容接口地址 |
| `MAIN_MODEL` | 主流程回复模型 |
| `EXTRACT_MODEL` | 记忆提炼模型 |
| `EMBEDDING_MODEL` | 向量模型；不可用时自动回退本地向量 |
| `MEMORY_TOP_K` | 每轮注入的非禁忌词记忆条数 |
| `MEMORY_TOKEN_BUDGET` | 记忆区块 token 预算 |
| `OFFLINE` | 设为 `true` 时完全离线运行 |
| `LOG_LEVEL` | 日志级别 |

注意：不要提交 `.env`，不要把 API Key、密码或真实用户数据写入仓库。

## 常用命令

```bash
# 生成模拟数据
python scripts/seed_data.py

# 启动工作台
python -m streamlit run app/ui.py --server.port 8501 --server.headless true

# 离线三幕演示
python scripts/demo.py

# 在线三幕演示
python scripts/demo.py --online

# 默认 realistic 评测
python scripts/evaluate.py

# 旧版 legacy 评测
python scripts/evaluate.py --case-set legacy

# 跳过对照组评测
python scripts/evaluate.py --skip-baseline

# 在线评测
python scripts/evaluate.py --online

# 全量测试
python -m pytest
```

## 系统架构

```text
顾客消息
  ↓
意图识别与工具路由
  ↓
订单 / 物流 / 商品 / 政策 / 顾客历史查询
  ↓
记忆检索与召回解释
  ↓
回复草稿生成
  ↓
校验：记忆应用、遗漏、禁忌词
  ↓
客服采纳 / 编辑 / 拒用 / 评分
  ↓
候选记忆审核
  ↓
正式记忆库：版本、回滚、生命周期、隐私脱敏
```

## 项目结构

```text
app/
  __init__.py      # build_agent，组装 Settings / LLM / Embedder / Tools / Memory / Session
  agent.py         # Agent 主流程：run_ticket / run_message / feedback / rating
  config.py        # .env 配置加载
  db.py            # SQLite schema 与旧库迁移
  embeddings.py    # API embedding 优先，本地 bigram 兜底
  httpclient.py    # OpenAI 兼容 HTTP 客户端
  llm.py           # 在线 LLM 客户端 + 离线规则 stub
  memory.py        # 记忆写入、检索、审核、拒用、版本、生命周期
  privacy.py       # 长期记忆与候选记忆隐私脱敏
  report.py        # 学习报告 Markdown
  session.py       # 多轮会话和消息存储
  textutil.py      # 文本归一化与相似度工具
  tools.py         # 订单、物流、商品、政策、顾客历史工具上下文
  ui.py            # Streamlit 客服工作台
  verify.py        # 禁忌词与记忆应用校验

scripts/
  demo.py          # 三幕演示
  evaluate.py      # 评测主脚本
  eval_cases.py    # realistic / legacy 案例集
  seed_data.py     # 模拟数据生成
  teach_cases.py   # 教学案例
  test_online.py   # 在线连通性测试

tests/
  test_*.py        # 145 项回归测试

data/
  *.json / *.db    # 本地生成物，不提交到仓库
```

## 已实现功能清单

- 客服工作台：生成草稿、查看参考记忆、校验报告、一键采纳、编辑后采纳。
- 多轮会话：会话选择、新建、删除、聊天记录展示、跨轮订单号复用。
- 工具上下文：按意图查询订单、物流、商品、政策和顾客历史。
- 记忆学习：从客服编辑中提炼候选记忆，并支持审核通过或驳回。
- 拒用反馈：客服可标记“本次不该用”的记忆，后续同意图召回降权。
- 评分反馈：顾客评分影响已应用记忆和新学习记忆的置信度。
- 版本治理：记忆更新、删除、废弃、恢复和遗忘降权前保存快照。
- 回滚能力：支持从历史版本恢复，回滚会生成新版本。
- 召回解释：展示语义相似、意图匹配、关键词重合、置信度、历史使用等原因。
- 生命周期：支持 active / pending / deprecated 状态和自动遗忘检查。
- 隐私保护：长期记忆入库前脱敏手机号、邮箱、身份证号、订单号和详细地址。
- 学习报告：生成 Markdown 格式的记忆学习与顾客反馈报告。

## 安全与隐私说明

- `.env` 被 `.gitignore` 排除，仓库只提供 `.env.example`。
- `data/*.db`、`data/*.json`、WAL/SHM 文件均为本地生成物，不提交。
- 聊天记录可保留顾客原始上下文，用于当前客服会话。
- 长期记忆、候选记忆、版本快照在写入前会经过脱敏处理。
- 订单号在长期记忆中视为敏感业务编号，会替换为 `[订单号]`。
- README 与示例数据不包含真实 API Key、密码或真实用户隐私。

## 评测口径说明

离线模式下，草稿和校验由 `app/llm.py` 内置规则生成，指标反映的是记忆存取链路是否连通，不代表真实模型能力。

真实模型效果请使用：

```bash
python scripts/evaluate.py --online
```

评测报告中的 `—` 表示该指标本次无数据或不适用，不表示 0，也不表示满分。

## 技术栈

- Python
- Streamlit
- SQLite
- pandas
- numpy
- python-dotenv
- OpenAI compatible API

## 设计文档

- [电商客服_设计方案.md](电商客服_设计方案.md)
- [反馈记忆Agent_设计方案.md](反馈记忆Agent_设计方案.md)
- [测试报告.md](测试报告.md)

## 后续可优化方向

- 补充真实模型在线评测报告。
- 将 Demo 视频链接补入 README。
- 增加更多真实客服长对话案例。
- 将隐私识别从规则扩展为更细粒度的实体识别。
