# 生产级 harness 复审

复审日期：2026-07-24

版本：v0.4.0

对应任务：TASK-0006

## 结论

数据与代码层已经从“能运行”升级为“默认拒绝不完整可信状态”：任务、来源和实体分别拥有显式状态机，错误日期和漂移报告会被离线校验捕获，命令按领域拆分。2026-07-25 经用户授权建立 Git 恢复基线后，真实仓库的 `doctor`、`git-readiness` 和完整 `make quality` 均已通过。

## 原审查问题关闭矩阵

| 缺口 | 机械约束 | 回归证据 |
|---|---|---|
| 一个来源即可模糊关闭多条验收标准 | `AC-*` 独立状态、证据和通过时间；全部 passed 才能 `task-done` | CLI 完整生命周期与任务校验测试 |
| 白名单域名 URL 可直接 verified | `source-add` 只能 registered/captured；官方来源必须有快照、哈希，再 `source-verify` | 直接核验 registered 来源被拒绝 |
| 实体空字段、错误年度、空核验时间可进入 | `program-add` 加锁、原子写入并执行全记录强校验 | 空代码、错误年度状态、空时间、非官方来源测试 |
| 重开复用旧证据 | `task-reopen` 清空每个验收项和聚合证据 | CLI 重开后逐字段断言 |
| 未来学习日志导致两套周统计不一致 | CLI 与报告共享 `weekly_minutes`，同时拒绝未来日期 | 单元与 CLI 失败路径测试 |
| 无 Git HEAD 仍宣称基线通过 | 数据正确性与 Git readiness 分开；无 HEAD 返回失败 | 临时无 HEAD 仓库集成测试 |
| `source-verify` 保留旧 claim | 核验命令强制传入并覆盖具体 claim | CLI 核验后读取台账断言 |
| 实体台账无受控生命周期 | 提供受锁 `program-add` / `program-update` / `program-retire`，候选全集通过校验后才原子替换；撤销保留原因与官方证据并可恢复 | CLI 实体新增、更新、撤销与恢复完整链路 |

## 已验证

- `python3 scripts/harness.py check`：通过，6 个任务、2 条来源、0 条学习记录、0 个实体。
- `python3 -m unittest discover -s tests -v`：72 项通过，包含并发写入、一致读取、跨日状态再生、真实本地 HTTP 取证、URL/私网边界、证据指针互斥、实体撤销/恢复、严格 schema、EOF 格式和 Git HEAD 基线证明。
- 隔离临时副本建立测试提交后执行 `make quality`：全部通过，证明当前实现具备完整提交基线时可端到端闭环。
- 2026-07-25 跨日复审发现并修复生成报告自然漂移：报告改为被 Git 忽略的投影，启动与质量入口在校验前自动刷新。
- 首次暂存复核发现并修复多余 EOF 空行；文本质量校验已加入对应机械门禁。
- `python3 -m compileall -q scripts`：通过。
- `sh -n init.sh`：通过。
- `git diff --check`：通过。
- `python3 scripts/harness.py git-readiness`：真实仓库通过，所有未忽略项目文件均已进入 HEAD。

## 仍需人工判断的边界

- 快照、哈希和官方域名只能证明“保存了什么”，不能自动证明网页语义确实支持 claim；`source-verify` 仍要求 agent 或用户阅读原文。
- 验收条件能强制逐项留证，不能自动判断自然语言验收描述是否被证据充分满足。
- 白名单控制官方域名和发布主体，不替代对记录机构代码、年份、附件上下文的人工核对。
- `source-attach` 支持从已登录浏览器人工保存页面；系统能校验文件位置和后续完整性，不能证明该文件最初来自声明的 URL。

## 关闭结果

1. Git 恢复基线已建立。
2. 真实仓库完整 `make quality` 已通过。
3. TASK-0006 已关闭，执行计划已移入 `completed/`。
