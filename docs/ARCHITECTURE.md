# Harness 架构

## 依赖方向

```text
scripts/harness.py
        │
        ▼
 harnesslib/cli.py
        │
        ▼
 harnesslib/commands/{project,tasks,sources,programs,study}.py
        │              │                 │
        │              ▼                 ▼
        │       harnesslib/capture.py  harnesslib/validation.py（聚合）
        │              │                 │
        │              │                 ▼
        │              │   harnesslib/validators/
        │              │   {tasks,sources,programs,study,learning,syllabus,repository}.py
        └──────────────┴──────────┬──────┘
                                  ▼
                       harnesslib/domain.py
                            │           │
                            │           ▼
                            │   harnesslib/learning.py（纯派生）
                            ▼
                       harnesslib/core.py

scripts/migrate_v3_to_v4.py       scripts/migrate_v4_to_v5.py
        │                                  │
        ▼                                  ▼
 harnesslib/migrations.py          harnesslib/migration_v5.py
        └────────────────┬─────────────────┘
                         ▼
                  harnesslib/core.py
```

- `core.py`：路径、配置、时间、原子写入、文件锁、哈希、URL 基础合同和通用
  格式化；不依赖其他内部层。
- `capture.py`：执行带大小、超时、逐跳 URL 与地址边界的显式网络取证；只依赖
  core。
- `learning.py`：只接收 records、atoms 和显式 `as_of`，派生 N/R/E/S、复测
  义务与错因原始计数；没有文件 I/O，也不读取当前时间。
- `domain.py`：任务依赖、两类证据规则、来源检查和状态报告；依赖 core 与
  learning 的纯派生接口。
- `validators/`：按状态域划分精确 schema 和跨记录不变量；共享校验器不执行
  网络请求。
- `validation.py`：在一把仓库锁保护的一致快照上加载台账、聚合校验器、检查
  跨数据集 ID、内容字节与生成文件漂移。
- `commands/`：只负责状态转换和事务边界，可调用 capture、core、domain 与
  validation；命令不能复制领域不变量。
- `cli.py`：定义参数和分派，不直接写台账。
- `migrations.py` 与 `migration_v5.py`：逐版本迁移的准备、哈希检查、apply、
  续跑和回滚；不参与普通读取路径。
- 两个 `migrate_*.py`：稳定、独立的升级入口；迁移不会隐藏在启动或检查中。

依赖只能按图中方向流动，回归测试会解析 import 并阻止反向依赖。

## v5 数据流

- 所有可变 JSON/JSONL 台账写入都在同一把仓库锁内完成，先写同目录临时文件，
  再原子替换。
- `learning_records.jsonl` 在单一文件中保存 run、attempt、cycle、retest、
  recall 与 review，使“冻结运行并创建复测义务”只需一次权威替换。
- `syllabus_atoms.jsonl` 是静态 fixture，只能通过普通代码评审与回归测试变更；
  运行命令不会隐式重写它。
- `programs.json` 始终包含 lifecycle 子文档。公开 fixture 使用空创世状态，
  不制造目录应用历史。
- 生成状态只从结构化数据派生，不把 Markdown 当作第二份可变状态；
  `docs/generated/status.md` 被 Git 忽略并可随时再生。
- 权威写入成功后，派生报告刷新失败只产生明确警告；修复路径后单独运行
  `report`，不能重试一次可能已经提交的权威写入。

## 公开发行边界

本仓库是合成 fixture，不是作者源的脱敏副本：

- 配置、台账、`CURRENT.md`、研究结论、快照和执行历史由公开仓独立维护；
- 共享 engine 只能从作者源的显式 `engine_paths` allowlist 单向投影；
- 禁止把真实数据做全局字符串替换后发布；
- 投影先在临时 Git 树执行禁词/绝对用户路径扫描和 `make quality-repo`，通过后
  才允许同步目标工作树；
- 同步命令不提交、不推送，也不会把作者源的数据目录当作输入。

机构专属的年度材料监测数据、解析器、命令扩展和专用回归属于 source-only
边界，不进入公开 fixture。共享 CLI 和迁移入口必须延迟加载这类扩展，使 fixture
在扩展文件不存在时仍能完成启动、v4→v5 迁移和全部仓库门禁。

## 设计约束

- 标准库优先，不引入运行时安装步骤。
- Harness 内置 HTTP 客户端只由显式 `source-capture` 调用；`check`、`report`、
  `test` 和所有质量门禁必须离线可重复。
- 网络取证在每次请求前重新检查协议、端口、主机和解析地址，禁用隐式代理并
  默认拒绝非公网地址；完整已观察链写回来源台账。
- `quality-worktree` 验证当前内容；`quality-local` 另加 Git 路径历史基线；
  `quality-repo` 使用不读取仓库外字节的 remote profile。三者不能互相冒充。
- Git 是历史恢复基线；哈希链只能发现意外漂移，不是抵抗有写权限攻击者的签名。
- 只有出现真实、重复的失败模式时才增加组件。新增字段或状态必须同时更新数据
  定义、迁移、测试和本文件。
