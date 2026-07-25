# 运行模型

## 核心循环

```text
基线检查 → 选择一个任务 → 明确验收条件 → 调研/学习
    ↑                                      ↓
交接与复盘 ← 质量门禁 ← 登记证据 ← 形成可复用产出
```

这套 harness 的目的不是让 agent 做更多动作，而是让每一步留下后续会话可读取、可验证的状态。

## 会话启动协议

1. 运行 `./init.sh`；它先刷新被 Git 忽略的生成状态，再执行只读诊断。
2. 若 doctor、数据检查或基础测试失败，先恢复基线。
3. 阅读 `CURRENT.md` 和生成状态报告。
4. 查看 Git 状态与最近提交，识别未交接改动。
5. 从 `task-list` 中选择一个未被依赖项阻塞的最高优先级任务。
6. 用 `task-start TASK-xxxx` 明确当前工作，不同时启动多个相互依赖的任务。

## 任务状态机

```text
pending ──task-start──> in_progress ──逐项验收 + task-done──> done
   ↑                                                          │
   └──────────────task-reopen（清空旧证据）────────────────────┘

in_progress ──task-block──> blocked ──task-resume（保留证据）──> in_progress
```

- `pending`：验收条件已定义，但尚未开始。
- `in_progress`：当前正在推进。
- `blocked`：存在明确外部阻塞，必须写出原因。
- `done`：所有验收条件已自检，并登记可定位的证据。

`done` 不是主观判断。每个 `AC-*` 都要先用 `task-criterion-pass` 绑定证据；`task-done` 不再接收临时补交的证据。`task-resume` 恢复同一次受阻执行并保留已验收证据；只有对已完成任务使用 `task-reopen` 时才清空旧结果，避免下一次执行复用旧证据。

## 来源到结论

1. 用 `source-add` 登记候选 URL 或本地文件；URL 来源初始为 `registered`。
2. 用 `source-capture` 抓取 URL，或用 `source-attach` 关联已保存的人工快照；
   人工附加时按顺序传入完整 `--observed-url` 链，状态进入 `captured`。
3. 检查快照内容、发布主体、适用年份、发布日期和具体结论。
4. 用 `source-verify` 写回核验后的 claim；只有满足全部门禁才能进入 `verified`。
5. 在研究笔记中引用 `SRC-xxxx`。
6. 若来源冲突或被新材料替代，用 `source-mark --status ... --reason ...` 保留原因，不要自行抹平。

只有已有取证内容的来源才能进入 `conflict`。冲突核对清楚后，重新执行 `source-verify` 并写入新的 claim；成功后冲突原因会清除。`superseded` 是终态，只能用于曾经 verified 的历史来源。

网络只出现在显式的 `source-capture`。抓取完成后，来源记录保存从原始 URL
到最终 URL 的完整重定向链。质量门禁不会联网，因此同一份工作树可以离线复现检查结果。

## 会话交接协议

1. 只提交稳定、可复用的结论到 `research/`。
2. 将来源编号或仓库相对路径登记为任务证据。
3. 更新 `CURRENT.md` 中不能由数据自动推导的决策、阻塞和风险。
4. 运行 `make report && make quality-local`；若 Git readiness 失败，先建立或恢复可提交基线。
   GitHub PR 另运行 `make quality-repo`，但它不替代仓库外资料字节核验。
5. 阅读 diff，确认未覆盖用户资料、未把待核验内容写成最终事实。
6. 向用户报告验证命令、结果和残余风险；不以“应该可用”代替证据。
