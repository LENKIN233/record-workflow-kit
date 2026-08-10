# 样例记录项目结构化研究 Harness

这是一个面向 **2026 年底阶段一、2027 级归档** 的本地调研与资料整理工作台。目标是筛选示例研究机构中阶段一涉及模块甲、模块乙的实体，并将记录事实、来源、任务、验收证据和学习记录放在同一套可审计流程里。

仓库中的机构、模块、路径、文件元数据和哈希均为合成占位，不对应真实项目或个人资料。

本仓库是生成型合成发行物：共享 engine 来自显式 allowlist，配置、台账和示例
文档是独立 fixture。请勿把真实项目数据写入本仓库；直接修改共享 engine 可能
在下一次发布投影时被覆盖。

设计重点是长周期可恢复：新会话能够从仓库内状态继续工作，任务不能无证据
关闭，关键数据写入有机械检查。当前运行合同为 Harness v0.6、schema v5。

## 快速开始

本项目需要 Python 3.11+，运行时只使用标准库。

```bash
./init.sh
make status
python3 scripts/harness.py task-list
```

测试依赖与运行时分离，并在 `requirements-dev.txt` 中精确锁定：

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
```

本机完整质量检查会读取并核对相邻资料的真实字节；仓库门禁则可在没有这些
私人文件的干净检出中运行：

```bash
make quality-worktree  # 当前任务内容，不要求新路径已进入 HEAD
make quality-local     # 内容门禁 + Git 路径历史基线；make quality 的别名
make quality-repo      # 干净检出与 CI；不证明仓库外文件 bytes
```

## 一次调研的最小闭环

```bash
# 1. 建立带验收条件的任务
python3 scripts/harness.py task-add \
  --title "核对记录目录中的核验项目" \
  --category "记录政策" \
  --due 2026-09-30 \
  --priority high \
  --acceptance "登记官方记录目录来源" \
  --acceptance "输出完整的实体代码与核验项目清单"

# 2. 开始任务；同一时间只允许一个 in_progress
python3 scripts/harness.py task-start TASK-0008

# 3. 先登记来源（此时只能是 registered）
python3 scripts/harness.py source-add \
  --title "2027 年周期记录实体目录" \
  --url "https://..." \
  --publisher "待核验" \
  --kind official \
  --claim "候选记录目录，内容尚待取证核验"

# 4. 显式抓取并保存快照，然后人工核验具体结论
python3 scripts/harness.py source-capture SRC-0003
python3 scripts/harness.py source-verify SRC-0003 \
  --publisher "示例登记机构" \
  --year 2027 \
  --published 2026-09-15 \
  --claim "2027 年目录列出实体代码、名称和完整阶段一项目"

# 5. 每条验收条件分别登记证据
python3 scripts/harness.py task-criterion-pass TASK-0008 AC-01 \
  --evidence SRC-0003
python3 scripts/harness.py task-criterion-pass TASK-0008 AC-02 \
  --evidence "research/记录政策/2027-记录目录.md"

# 6. 任务仍为 in_progress 时先验证内容
make quality-worktree

# 7. 内容门禁通过且全部 AC 均 passed 后关闭，再重验最终状态
python3 scripts/harness.py task-done TASK-0008
make quality-local
```

验收条件有两个互不混用的证据命名空间：`evidence` 保存已核验来源编号或仓库
相对文件，`record_evidence` 保存已冻结、满足状态要求的结构化学习记录 ID。
研究类任务即使绑定记录证据，也不能绕过官方来源和专题产出的要求。

其他常用操作：

```bash
# 记录学习
python3 scripts/harness.py study-log \
  --subject 模块甲 \
  --minutes 90 \
  --topic "专题甲" \
  --note "完成 12 道题，错 3 道"

# 审阅任务验收、来源取证和完整实体项目
python3 scripts/harness.py task-show TASK-0008
python3 scripts/harness.py source-show SRC-0003
python3 scripts/harness.py program-show 990101 --year 2027
# 录入/更新实体时四类字段必须各有一条可定位的官方证据
python3 scripts/harness.py program-add \
  --code 990101 \
  --name 基础模块 \
  --institution 示例研究机构 \
  --direction 方向甲 \
  --subject 601=模块甲 \
  --subject 801=模块乙 \
  --year 2027 \
  --evidence "identity=SRC-0003@记录目录实体条目" \
  --evidence "research_directions=SRC-0003@研究方向栏" \
  --evidence "exam_subjects=SRC-0003@阶段一项目栏" \
  --evidence "verification_status=SRC-0003@2027 年在招条目"
# 官方目录修订后使用 program-update 原子替换同年度记录
python3 scripts/harness.py program-retire 990101 \
  --year 2027 \
  --evidence "SRC-0004@修订目录中该实体已移除的条目" \
  --reason "官方修订目录已移除该实体"

# 从模板生成笔记
python3 scripts/harness.py note-new \
  --template research-note \
  --title "2027 记录目录核对"
```

## 目录约定

| 路径 | 用途 |
|---|---|
| `config/project.json` | 唯一的项目目标与时间配置 |
| `AGENTS.md` | Agent 的最小入口、启动和交接协议 |
| `CURRENT.md` | 无法自动生成的决策、风险和人工判断点 |
| `docs/` | 运行模型、数据定义、质量规范、计划和审计记录 |
| `docs/generated/status.md` | 由台账生成且被 Git 忽略的当前状态；启动和质量检查会自动刷新，禁止手改 |
| `data/sources.jsonl` | 来源台账；一行一条 JSON |
| `data/tasks.jsonl` | 带状态、依赖、验收条件和证据的任务台账 |
| `data/study_logs.jsonl` | 学习日志 |
| `data/syllabus_atoms.jsonl` | 非空的静态合成考纲原子 fixture |
| `data/learning_records.jsonl` | run、attempt、cycle、retest、recall、review 结构化过程记录 |
| `data/programs.json` | 实体与核验项目结构化清单 |
| `research/` | 按记录、实体、阶段一、阶段二、结果数据整理的结论 |
| `snapshots/` | 官方网页或文件的本地快照；文件名应带日期 |
| `notes/daily/` | 日常研究和学习笔记 |
| `plans/` | 总体资料整理路线 |
| `templates/` | 统一记录模板 |
| `scripts/harness.py` | 工作台命令行入口 |
| `scripts/migrate_v3_to_v4.py` | 历史 v3→v4 显式迁移入口 |
| `scripts/migrate_v4_to_v5.py` | 当前 v4→v5 显式、可续跑迁移入口 |
| `scripts/harnesslib/` | 存储、领域、取证、校验和分域命令实现 |
| `requirements-dev.txt` | 精确锁定的测试与覆盖率依赖；不进入运行时 |
| `tests/` | Harness 回归测试 |

模块甲和模块乙的大型资料仍保留在相邻目录：

- `../模块甲/`
- `../模块乙/`

Harness 只引用它们，不复制，避免出现多个版本。

## Schema 迁移

迁移不会藏在启动、读取或 `doctor` 中。当前 checkout 已是 schema v5，无需
重复迁移。升级旧的 v4 fixture 时，先准备至少一条符合精确合同的合成考纲原子，
然后显式运行：

```bash
python3 scripts/migrate_v4_to_v5.py \
  --syllabus-atoms path/to/syllabus-atoms.jsonl
```

迁移会创建空的 `data/learning_records.jsonl`，为每个验收条件增加
`record_evidence`，升级实体台账并初始化空生命周期。fixture 模式不需要也不应
加入机构专属年度材料监测数据。更早版本先按顺序运行 v3→v4，再运行 v4→v5；
每个入口都保存 manifest、哈希和回滚所需原字节，不能跳版本手改。

## 结构化学习证据

`study_logs.jsonl` 继续记录轻量时长；schema v5 的
`learning_records.jsonl` 另行保存冻结运行、作答、复测周期、复测结果、回忆和
独立复核。状态报告只从这些原始记录与静态考纲原子派生计数，不把过程数据压成
能力分数、成功概率或现实结论。公开仓默认保持空学习台账，避免把合成示例误写
成真实进度。

## 证据标准

1. 记录实体、核验项目、报名和阶段二规则必须优先采用机构、登记机构或公共登记处官方材料。
2. 每条会影响申报决策的事实都要登记来源、核验日期和适用年份。
3. “原文事实”“根据多条材料作出的推断”“个人经验”必须明确区分。
4. 经验帖只能补充资料整理方法，不能单独证明当年记录政策。
5. 新年份简章发布后，旧年份材料保留作对比，但不得继续标为当前有效。
6. 实体身份、研究方向、完整阶段一项目和核验状态分别记录
   `source_id + locator`，整体来源编号不能代替字段定位。

`verified` 只表示“已保存内容、哈希一致，并完成了人工语义核验”，不表示程序能够自动证明网页内容真实。官方来源还必须同时满足官方域名、官方发布主体和本地快照三项门禁。

详细知识地图见 `docs/index.md`，协作入口见 `AGENTS.md`。
