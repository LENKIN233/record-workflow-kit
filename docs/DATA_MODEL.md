# 数据模型

结构化台账采用 UTF-8 JSON/JSONL，当前 schema 为 v4。JSONL 文件每行一个完整对象；写入由 `scripts/harness.py` 加锁并原子替换，避免半写入。所有对象都采用精确字段合同：缺字段和未知字段都会失败，拼写错误不能被静默接受。

## `data/tasks.jsonl`

必填字段：

| 字段 | 含义 |
|---|---|
| `id` | `TASK-0001` 形式的稳定编号 |
| `title` | 可执行、单一目标的任务名 |
| `category` | 记录政策、实体与负责人、阶段一、阶段二、结果数据或学习 |
| `due` | 可为空的 `YYYY-MM-DD` 截止日期 |
| `priority` | `high`、`medium`、`low` |
| `status` | `pending`、`in_progress`、`blocked`、`done` |
| `acceptance_criteria` | 至少一个带稳定 ID、状态、证据和通过时间的验收对象 |
| `evidence` | 从各验收对象聚合生成的来源编号或仓库相对文件路径 |
| `blocked_by` | 前置任务编号列表 |

状态相关字段：`block_reason`、`created_at`、`started_at`、`completed_at`。

单条验收对象格式：

```json
{
  "id": "AC-01",
  "description": "登记官方记录目录来源",
  "status": "pending",
  "evidence": [],
  "passed_at": null
}
```

只有 `pending` 和 `passed` 两种状态。`passed` 必须有有效证据和带时区时间；阻塞后 `task-resume` 保留本轮证据，已完成任务被 `task-reopen` 时所有验收对象及顶层聚合证据一并清空。

## `data/sources.jsonl`

| 字段 | 含义 |
|---|---|
| `id` | `SRC-0001` 形式的稳定编号 |
| `title` | 页面或文件标题 |
| `publisher` | 发布主体，不能用网站域名代替机构名 |
| `kind` | `official`、`secondary`、`local` |
| `url` / `local_path` | 至少一个存在 |
| `final_url` | 网络取证实际到达的最终 URL |
| `redirect_chain` | 从原始 URL 到最终 URL 的完整已观察链；本地文件为空数组 |
| `snapshot_path` | 仓库内不可覆盖的本地快照 |
| `published_at` | 已知时使用 `YYYY-MM-DD` |
| `publication_note` | 无法确定发布日期时的明确说明 |
| `applicable_year` | 所支持的适用年份 |
| `checked_at` | 最近人工核验日期 |
| `captured_at` / `verified_at` | 取证和语义核验的带时区时间 |
| `content_type` / `content_length` | 已保存内容的类型和字节数 |
| `sha256` | 本地文件或快照内容哈希 |
| `claim` | 该来源实际支持的具体结论 |
| `status` | `registered`、`captured`、`verified`、`superseded`、`conflict` |
| `status_reason` / `status_changed_at` | 冲突或淘汰原因，以及最近状态变更时间 |

正常状态路径为 `registered → captured → verified`。`source-add` 不能直接生成 `verified`；官方来源必须具有白名单内原始 URL、未跳出白名单的最终 URL、快照、内容哈希、官方发布主体、适用年份，以及 `published_at` 或 `publication_note`。

网络来源在 `registered` 状态时 `redirect_chain` 为空；完成抓取或人工附加快照后，首项必须等于 `url`，末项必须等于 `final_url`，最多记录 5 次重定向。链中每个官方 URL 都必须仍在官方域名范围内。重复跳转会保留，便于审计真实响应行为。

`local_path` 与 `snapshot_path` 是互斥的取证内容指针，哈希只对应其中唯一一个文件。官方来源不能用普通 `local_path` 绕过快照链：先登记原始 URL，再用 `source-capture` 或 `source-attach` 生成或关联 `snapshots/` 下的不可变证据。人工附加必须按请求顺序重复传入 `--observed-url`；只知道最终 URL 而不知道中间跳转时，不能伪装成完整观察链。

`applicable_year` 不得晚于当前项目的目标适用年份；进入下一流程周期前应先显式更新项目配置和相关基线，而不是把未来周期材料混入当前台账。

`source-mark` 是进入 `conflict` 或 `superseded` 的唯一命令，并强制记录原因。只有已有取证内容的来源可以标记冲突，重新执行 `source-verify` 可以在复核后恢复可信状态。`superseded` 仍可证明对应旧年度的历史任务或往年实体基线，但不能支撑目标年度 `confirmed_current` 实体；它只能来自曾经 verified 的来源且不可逆。`conflict` 不能作为可信证据。

## `data/programs.json`

每个经官方目录确认的实体至少应包含：

- `code`
- `name`
- `institution`
- `research_directions`
- `exam_subjects`（完整项目代码与名称）
- `applicable_year`
- `verification_status`（目标年度为 `confirmed_current`，往年为 `baseline_previous`，目录撤销后为 `withdrawn`）
- `field_evidence`
- `verified_at`
- `created_at`
- `withdrawal_reason` / `withdrawn_at`（仅 `withdrawn` 状态填写）

`field_evidence` 必须且只能包含四类字段证据，每类至少一条：

```json
{
  "identity": [
    {"source_id": "SRC-0003", "locator": "记录目录中 070101 条目"}
  ],
  "research_directions": [
    {"source_id": "SRC-0003", "locator": "070101 条目的研究方向栏"}
  ],
  "exam_subjects": [
    {"source_id": "SRC-0003", "locator": "070101 条目的阶段一项目栏"}
  ],
  "verification_status": [
    {"source_id": "SRC-0003", "locator": "2027 年目录中的在招条目"}
  ]
}
```

实体只能经 `program-add`、`program-update` 或 `program-retire` 原子写入。新增和更新通过可重复的
`--evidence FIELD=SRC-ID@来源定位` 传入四类证据；来源集合从字段证据派生，不再维护容易漂移的整体 `source_ids`。更新会保留首次 `created_at`，并刷新核验时间、完整项目和字段出处；它也能在官方目录恢复记录后将 `withdrawn` 记录恢复为对应年度的活动状态。

撤销通过 `--evidence SRC-ID@来源定位` 替换 `verification_status` 证据，并必须使用至少一个同年度 `verified` 官方来源；身份、方向和项目的既有历史证据保留。只有字段非空、完整项目同时包含模块甲和模块乙、所有字段证据可信且年度一致时才能进入。未来年份被拒绝；只有目标年度的 `confirmed_current` 计入“已确认实体”。

## Schema 迁移

迁移不会在启动或读取时隐式发生。v3 仓库必须显式执行：

```bash
python3 scripts/migrate_v3_to_v4.py
```

空实体台账可直接迁移；非空台账必须提供 `--evidence-map`，以
`实体代码/适用年份` 为键逐实体补齐四类真实定位。若 v3 已有取证后的网络
来源，还必须用 `--redirect-chain-map` 按 `SRC-ID` 给出当时实际观察到的完整
URL 数组；迁移不会用两个端点伪造中间跳转。

迁移先保存原始/目标哈希和备份，再按 sources、programs、config 的顺序原子
替换；apply、校验、状态报告与 complete 标记始终持有同一仓库锁。重复执行会
确认已完成或续跑部分写入；完成后发生的合法 v4 写入不会被误判为迁移冲突。
未完成迁移中，任一文件既不匹配迁移前也不匹配迁移后哈希时会停止，不覆盖
人工修改。迁移状态保存在被 Git 忽略的
`.harness-migrations/v3-to-v4/`。

## `data/study_logs.jsonl`

每条记录必须包含日期、项目、分钟数、主题、字符串类型的补充说明和创建时间。未来日期会被 CLI 与校验器同时拒绝。本周统计限定在本周一至今天，CLI 和生成报告共享同一计算函数。

## 路径和边界

- 数据中的路径必须是相对路径。
- 允许引用仓库内文件，以及配置明确列出的 `../模块甲`、`../模块乙`。
- 不接受任意绝对路径或逃逸到其他目录。
- 快照只能位于 `snapshots/`。

网络抓取的最大内容、超时和私网主机精确白名单由 `config/project.json` 的 `source_capture_*` 字段控制。私网白名单默认为空，不接受通配符。
