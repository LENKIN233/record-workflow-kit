# v0.5 远端门禁与证据加固复审

- 日期：2026-07-25
- 对应任务：TASK-0007
- 分支：`agent/harden-research-harness`
- 状态：completed；历史远端已归档，当前公开发行不继承其对象库

## 结论

本轮把 harness 从“仅在开发机完整可验”升级为两层明确门禁：仓库自身可以在
没有私人资料的干净 GitHub checkout 中复现，本机仍严格核对相邻 PDF 的真实
字节。Schema v4 同时关闭未知字段、网络重定向链和实体整体来源无法定位三个
缺口；迁移显式执行，不在启动或读取时偷偷改写数据。

## 缺口关闭矩阵

| 缺口 | 关闭方式 | 机械证据 |
|---|---|---|
| CI 依赖仓库外 PDF | `quality-repo` 只跳过外部 bytes，仓库内证据仍读取 | `Makefile`、`validation.py`、integration tests |
| 本机严格度被稀释 | `quality-local` 保留存在、大小、SHA-256 检查 | `test_local_profile_detects_external_byte_drift` |
| 未知字段被忽略 | 所有结构化对象使用精确字段集合 | `test_exact_schema.py` |
| 官方重定向检查过晚 | 初始 URL 和每跳目标在请求前校验，禁用隐式代理 | `test_capture_security.py` |
| 抓取路径不可审计 | `redirect_chain` 保存完整已观察链并校验首尾 | source capture integration test |
| 实体出处粒度过粗 | 四类 `field_evidence` 分别保存 `source_id + locator` | program lifecycle integration test |
| Schema 升级无迁移 | v3→v4 全事务持锁、保存前后哈希，不伪造历史跳转，可重复确认和续跑 | `test_migration_v4.py` |
| 行覆盖掩盖分支与 CLI | branch coverage + subprocess patch + relative merge | `.coveragerc`、`make coverage` |
| 示例测试无法探索畸形结构 | 5 条 Hypothesis 性质测试，每条 100 个样例 | `test_properties.py` |

## 本地验证

- `python3 -m unittest discover -s tests -v`：102 项通过。
- `make coverage`：CLI 子进程合并成功，语句与分支综合覆盖 76.38%，
  `fail_under = 74`。
- `python3 scripts/harness.py check --profile local`：2 个仓库外 PDF 的真实
  bytes、大小和 SHA-256 通过。
- `python3 scripts/harness.py check --profile remote`：不挂载相邻资料也能通过，
  并明确报告 2 条外部引用未验证 bytes。
- v3→v4 在真实空实体台账运行成功；没有为任何实体补造 locator。
- `compileall`、`sh -n init.sh`、`git diff --check`：通过。

## 发布结论

历史发布曾完成 PR、`quality` 与 main 保护规则的验收，TASK-0007 因而关闭。
后续复审发现 GitHub repository ID 会保留不可达历史对象，因此该远端已转为
私有归档；新的公开发行必须使用全新 repository ID，并验证旧提交 SHA 不可达。

## 保留边界

- `quality-repo` 不能证明仓库外资料字节未漂移；该保证只属于
  `quality-local`。
- `verified` 仍包含人工语义判断，不代表程序自动证明网页发布者或自然语言事实。
- `urllib` timeout 不是整个抓取的严格墙钟截止，系统 DNS 也不严格受该参数
  控制；DNS rebinding 是当前本地、显式、低频抓取模型下记录的残余风险。
- Mutation testing、完整 JSON Schema、自建 HTTP/TLS 栈和常驻多 agent
  编排不进入本轮范围；没有真实重复故障前不增加这些组件。
