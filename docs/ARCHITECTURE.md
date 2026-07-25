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
        │              │       ▼
        │              │   harnesslib/validators/{tasks,sources,programs,study,repository}.py
        └──────────────┴───────┬─────────┘
                               ▼
                    harnesslib/domain.py
                               │
                               ▼
                     harnesslib/core.py

scripts/migrate_v3_to_v4.py
        │
        ▼
 harnesslib/migrations.py ───────────────► harnesslib/core.py
```

- `core.py`：路径、配置、时间、原子写入、文件锁、哈希和通用格式化；不依赖其他内部层。
- `capture.py`：有大小、超时和重定向边界的显式网络取证；只依赖 core。
- `migrations.py`：显式 schema 迁移的准备、哈希检查、续跑和回滚原语；
  只依赖 core，不参与普通读取路径。
- `domain.py`：任务依赖、证据规则、来源检查和状态报告；只依赖 core。
- `validators/`：按状态域划分的纯校验函数；只依赖 core 和 domain。
- `validation.py`：加载各台账、聚合校验器并检查跨数据集 ID 与生成文件漂移。
- `commands/`：按任务、来源、实体、学习与项目诊断分域的写操作；可以调用 capture、core、domain、validation。
- `cli.py`：只定义参数和分派，不包含状态转换。
- `harness.py`：稳定、极薄的日常命令行入口。
- `migrate_v3_to_v4.py`：独立升级入口；迁移不会隐藏在 doctor、check 或读取中。

依赖只能按图中方向流动，测试会解析 import 并阻止反向依赖。

## 设计约束

- 标准库优先，不引入运行时安装步骤。
- 所有可变台账写入均在同一把仓库锁内完成；`status`、`check`
  和 `doctor` 也在该锁下获取一致读取快照，避免读到“台账已替换、报告尚未替换”的事务中间态。
- JSONL 更新先写同目录临时文件，再原子替换。
- 生成状态只从结构化数据推导，不把 Markdown 当作第二份可变状态；
  `docs/generated/status.md` 被 Git 忽略，并由启动与质量入口自动刷新，
  避免日期自然变化制造每日提交噪声。
- 共享不变量集中在 domain/validation；命令层只负责状态转换和事务边界。
- 只有 `source-capture` 会联网；`check`、`report`、`test` 与 `quality` 必须离线可重复。
- 网络取证在请求发出前逐次检查重定向、禁用隐式代理并默认拒绝非公网地址；
  私网测试主机必须在配置中精确列出，完整已观察链写回来源台账。
- GitHub 使用不读取仓库外字节的 `quality-repo`；本机 `quality-local`
  继续验证相邻资料真实字节，二者不互相冒充。
- Git 是唯一历史恢复基线；所有未忽略项目文件都必须进入 `HEAD`，不再依赖
  容易随新增模块漂移的手写关键文件清单，也不维护第二套事件日志。

## 扩展原则

只有出现真实、重复的失败模式时才增加新组件。新增字段或状态必须同时更新数据定义、校验、迁移方式和测试；新增层必须更新本文件及依赖方向测试。
