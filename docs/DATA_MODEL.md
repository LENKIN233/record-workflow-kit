# 数据模型

结构化台账采用 UTF-8 JSON/JSONL，当前事务合同为 schema v5。JSONL 每行是一个
完整对象；由 Harness CLI 管理的写入持有仓库锁并使用同目录原子替换。所有对象
都采用精确字段合同：缺字段和未知字段都会失败，拼写错误不能被静默接受。

公开仓只包含合成 fixture。字段结构、状态机和校验行为是真实的，机构、模块、
来源、路径和过程记录均不代表现实项目。

## `config/project.json`

配置必须同时声明 `schema_version: 5` 与 `harness_version: "0.6.0"`。目标周期、
目标模块、研究分类、官方发布主体、官方域名、相邻资料目录、抓取限制和时区都只
从这里读取。公开发行物的 `public_projection` 精确为：

```json
{"mode": "fixture"}
```

fixture 不能声明作者源目标、远端、engine allowlist 或禁词；这些字段只属于维护
共享 engine 的 source 仓。

## `data/tasks.jsonl`

任务精确包含稳定 ID、标题、分类、截止日、优先级、状态、验收条件、聚合证据、
依赖、阻塞原因和三个生命周期时间。状态固定为 `pending`、`in_progress`、
`blocked`、`done`，同一时间最多一个任务为 `in_progress`。

单条验收条件格式：

```json
{
  "id": "AC-01",
  "description": "登记官方记录目录来源",
  "status": "pending",
  "evidence": [],
  "record_evidence": [],
  "passed_at": null
}
```

`evidence` 只接受已核验来源 ID 或存在的仓库相对文件；`record_evidence` 只接受
满足状态要求的冻结学习记录 ID：`ATT-*`、已完成的 `RET-*` 或 complete 的
`RCL-*`。两类证据使用不同解析规则，记录 ID 不会落入路径解析。`passed` 至少
需要一类有效证据和带时区的 `passed_at`；研究任务仍必须有已核验官方来源和
对应 `research/<category>/` 产出。

`task-resume` 保留同一次受阻执行已经通过的验收条件；`task-reopen` 会同时清空
两类逐项证据、通过时间和顶层聚合证据，避免新一轮任务复用旧结论。

## `data/sources.jsonl`

来源记录包含 ID、标题、发布主体、类型、原始/最终 URL、完整已观察跳转链、唯一
内容指针、发布日期说明、适用年份、核验时间、内容元数据、SHA-256、具体 claim
和状态生命周期。类型为 `official`、`secondary` 或 `local`；状态为
`registered`、`captured`、`verified`、`superseded` 或 `conflict`。

正常状态路径为 `registered → captured → verified`。官方来源必须从白名单原始
URL 开始，保存不可变快照和完整跳转链，并同时满足内容哈希、官方发布主体、适用
年份以及发布日期或明确的日期说明。`verified` 表示快照与 claim 已人工复核，
不表示程序自动证明自然语言事实。

`local_path` 与 `snapshot_path` 互斥，哈希只对应唯一内容文件。`secondary` 禁止
使用 `local_path`，进入可信历史状态时必须保留公开稳定 URL 和仓库快照；它只能
证明“某公开页面曾表达该内容”，不能单独证明官方规则。

普通网络来源保留实际观察到的完整跳转链。secondary URL 使用更严格的稳定公开
HTTPS 合同：禁止本地/特殊用途主机、fragment、凭据和跟踪参数；需要去敏的外部
采集必须先审查原链，再把逐跳 canonical URL 交给 `source-attach`，不能伪造未
观察到的中间跳转。

`applicable_year` 最多可以是当前目标年加一，只用于在当前周期仍有效时隔离预
登记下一周期材料；它不会自动改变当前目标或把未核验材料升级为有效结论。
`superseded` 只能来自曾经 `verified` 的来源且不可逆；`conflict` 不能作为可信
任务或实体证据。

公开 fixture 的两条合成来源保持 `registered`，只为静态考纲原子提供可定位的
合成出处。它们不构成现实证据，严格来源审计因此可以继续报告未闭环。

## `data/syllabus_atoms.jsonl`

考纲原子是静态、经代码评审变更的合成 fixture。每条记录精确包含：

- `id`、`subject_code`、`subject_name`；
- `module_id`、`module_name`；
- `source_id`、升序且不重复的正整数 `official_pages`、
  `official_locator`；
- `title`；
- `primary_unit` 与非空 `reinforcement_units`。

`primary_unit` 和强化单元只能使用 `U1`—`U16`，主单元不能在强化单元中重复。
原子 ID 必须唯一，文件至少包含一条记录。公开 fixture 为模块甲、模块乙各保留
一条最小原子，足以验证合同但不声称覆盖任何现实考纲。

## `data/learning_records.jsonl`

结构化学习过程采用单一追加式台账，记录类型固定为：

- `run`：诊断、整套或练习运行及其冻结范围；
- `attempt`：单题作答、用时、资源暴露、等级、错因和 atom 证据；
- `cycle`：从原始作答冻结的 D+1、D+3、D+7 复测义务；
- `retest`：到期复测的 completed 或 missing 结果；
- `recall`：独立回忆结果；
- `review`：对已有证据的追加式独立复核。

每种类型有独立 ID 前缀与精确字段集合。校验器拒绝未选题作答、未冻结运行、
重叠的连续作答区间、提前复测、迟做覆盖 missing 分母、未来时间以及未知字段。
状态报告只按显式 `as_of` 从原始记录与考纲原子派生 N/R/E/S、复测义务和错因
原始计数，不产生能力分数或结果预测。公开 fixture 的该文件为空。

## `data/programs.json`

顶层精确包含 schema、目标年份、机构信息、最近核验时间、实体数组、说明和
`admission_lifecycle`。每个实体记录代码、名称、机构、方向、完整项目、适用年份、
核验状态、四类字段证据、创建/核验时间及可空撤销字段。

`field_evidence` 必须分别保存 identity、research_directions、exam_subjects、
verification_status 的 `source_id + locator` 数组。整体来源编号不能替代具体字段
定位；活动状态和适用年份必须一致。

schema v5 的生命周期子文档使用 `artifact_schema_version: 1`。公开 fixture 的
创世状态固定为：

```json
{
  "artifact_schema_version": 1,
  "batch_count": 0,
  "last_batch_id": null,
  "head_digest": "0000000000000000000000000000000000000000000000000000000000000000",
  "batches": []
}
```

非空生命周期批次冻结目录应用动作、年度、来源定位、状态转换、完整投影摘要和
前序摘要。哈希链用于发现单文件中的意外改写，不是签名；能够修改文件的人也能
重算摘要，恶意改史防护仍依赖 Git 历史。公开 fixture 不承载机构专属年度监测
数据，因此生命周期从空状态开始。

## `data/study_logs.jsonl`

轻量学习日志记录日期、模块、分钟数、主题、补充说明和创建时间。未来日期会被
CLI 与校验器同时拒绝；本周统计限定在本周一到明确的报告日期。它与结构化学习
过程台账职责不同，不能互相替代。

## Schema 迁移

迁移不会在启动、读取、`doctor` 或 `check` 中隐式发生。历史 v3 数据先运行：

```bash
python3 scripts/migrate_v3_to_v4.py
```

当前 v4→v5 使用：

```bash
python3 scripts/migrate_v4_to_v5.py \
  --syllabus-atoms path/to/syllabus-atoms.jsonl
```

如果 v4 仓已经有完全相同且合法的 `data/syllabus_atoms.jsonl`，可以省略显式
输入。迁移会：

1. 原样保留 `study_logs.jsonl`；
2. 新建空 `learning_records.jsonl`；
3. 规范化并保留非空考纲原子；
4. 为每个验收条件加入空 `record_evidence`；
5. 将实体台账升到 v5 并初始化空生命周期；
6. 最后切换配置为 schema 5、Harness 0.6.0。

fixture 模式不需要年度监测种子。迁移在 `.harness-migrations/v4-to-v5/` 保存
原始/目标哈希、原字节备份、apply 顺序和状态；任一当前文件既不匹配迁移前也不
匹配迁移后哈希时停止，不覆盖人工修改。校验或状态报告失败会恢复原始权威文件，
重复执行只确认完成状态或安全续跑。

## 路径和边界

- 数据中的路径必须是相对路径。
- 允许引用仓库内文件，以及配置明确列出的 `../模块甲`、`../模块乙`。
- 不接受任意绝对路径、路径逃逸或借助符号链接越过允许根目录。
- 快照只能位于 `snapshots/`，已有文件不得覆盖。

网络抓取的最大内容、超时和私网测试主机精确白名单由
`config/project.json` 的 `source_capture_*` 字段控制。白名单默认为空，不接受
通配符、scheme、端口或路径。
