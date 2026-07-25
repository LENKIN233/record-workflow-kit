# Agent harness 设计依据

核验日期：2026-07-24

本页只记录会影响本仓库设计的原则，不复制厂商文章全文。

## OpenAI

### Harness engineering: leveraging Codex in an agent-first world

官方链接：https://openai.com/index/harness-engineering/

采用的原则：

- 人负责目标、验收标准与判断，agent 执行并形成反馈循环。
- 仓库内、版本化、可发现的知识才是可靠的 agent 上下文。
- `AGENTS.md` 应是简短地图，而不是不断膨胀的百科全书。
- 计划、进度与决策应成为一等工件，复杂任务需要可交接的执行计划。
- 文档规则要尽可能升级为 lint、测试或结构化约束。
- 失败应被视为缺少工具、上下文、护栏或反馈的信号。

### Codex best practices

官方文档：https://learn.chatgpt.com/guides/best-practices

采用的原则：

- 请求和项目都应明确 Goal、Context、Constraints、Done when。
- `AGENTS.md` 记录仓库布局、构建/测试命令、约束和验证标准。
- agent 生成后还要运行测试、检查结果并审阅 diff。

## Anthropic

### Effective harnesses for long-running agents

官方链接：https://www.anthropic.com/engineering/effective-harnesses-for-long-running-agents

采用的原则：

- 用结构化任务/功能清单阻止 agent 过早宣布完成。
- 每次只推进一个增量，开始时读取进度与 Git 状态。
- 完成状态必须经过实际验证，不能通过删除或弱化验收项获得。
- 会话结束要留下明确进度和可恢复状态。

### Harness design for long-running application development

官方链接：https://www.anthropic.com/engineering/harness-design-long-running-apps

采用的原则：

- 长任务应拆成可处理的阶段，并用结构化工件交接上下文。
- 规划者和评价者的价值来自明确的、可评分的标准。
- 保持最简单的有效 harness；每个组件都在编码对模型能力的假设，应定期验证是否仍有价值。

## 对本项目的具体落地

- `AGENTS.md` 缩为导航和固定协议。
- `docs/` 成为知识地图，`research/` 保存领域结论。
- `tasks.jsonl` 强制每条验收条件独立登记状态、证据和通过时间。
- 来源经过注册、内容取证和语义核验三段状态，避免把 URL 存在误当作结论可信。
- 实体数据只能通过受锁、原子、全记录校验的命令写入。
- `CURRENT.md` 只保存不能自动生成的交接信息，事实状态由数据生成。
- `init.sh` 提供一致的会话启动检查。
- `make quality` 将数据不变量、故障路径测试和 Git 可恢复性机械化。
- 不引入模型 API、复杂编排器或多 agent 常驻系统；当前规模不需要这些复杂度。
