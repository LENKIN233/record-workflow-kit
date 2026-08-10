# Agent 入口

本仓库服务于 **2026 年底阶段一、2027 级归档** 的结构化研究准备。目标是确认示例研究机构中阶段一包含模块甲、模块乙的实体，并形成可追溯的申报与资料整理依据。

`AGENTS.md` 只负责导航。详细规则以 [docs/index.md](docs/index.md) 为入口，不在这里复制。

## 每次开始

1. 确认工作目录为本仓库根目录。
2. 运行 `./init.sh`；若失败，先修复基线，不叠加新工作。
3. 阅读 `CURRENT.md`、`docs/generated/status.md` 和相关专题文件。
4. 查看 `git status --short` 与最近提交，不覆盖用户已有改动。
5. 从任务台账选择一个最高优先级的未完成任务；复杂工作先建立执行计划。

## 工作规则

- 一次只推进一个明确任务，使用 `task-start` 标记。
- 会变化的信息必须联网核验；记录事实优先使用机构、登记机构、公共登记处等官方一手来源。
- 关键事实先登记来源，再写结论；标明适用适用年份和核验日期。
- 原始事实、推断和个人建议分开写。冲突信息不得静默合并。
- 稳定结论写入 `research/`，原始快照写入 `snapshots/`，执行决策写入 `docs/exec-plans/`。
- 不移动、重命名或复制 `../模块甲/` 与 `../模块乙/` 中的大型资料。
- 不直接手改生成文件 `docs/generated/status.md`。

## 完成与交接

1. 对照每个 `AC-*` 自检，并用 `task-criterion-pass` 将来源/文件证据或冻结的
   结构化记录证据绑定到具体验收条件。
2. 更新 `CURRENT.md` 中不能由台账生成的决策、风险或阻塞项。
3. 任务仍为 `in_progress` 时运行 `make quality-worktree`；失败时不得关闭任务。
4. 内容门禁通过且全部验收条件均为 `passed` 后，才运行 `task-done`；重开会
   清空旧证据。
5. 运行 `make quality-local` 重验关闭状态并检查 Git 路径历史基线。若只有
   readiness 失败，单独报告未进入 `HEAD` 的路径，不把它冒充内容失败。
6. 检查 diff，说明内容门禁、路径基线、未提交修改和剩余风险。除非用户明确
   要求，不自动提交。

## 关键命令

```bash
./init.sh
make status
python3 scripts/harness.py task-list
python3 scripts/harness.py source-list
python3 scripts/harness.py git-readiness
make report
make quality-worktree
make quality-local
make quality
```
