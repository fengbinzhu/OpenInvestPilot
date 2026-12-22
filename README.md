# OpenInvestPilot

[在线演示](https://openinvestpilot.ai/) · [网站整体设计](docs/website-design.md) · [V1 技术方案与工作计划](docs/v1-plan.md)

OpenInvestPilot 是面向普通投资者的量化策略社区原型。你可以在策略广场挑选一条策略，查看它在不同交易日的持仓，复制到工作台调整参数，再比较回测结果。

## 本地运行

按 [Windows 开发指南](docs/dev-setup.md)和[盘后回放指南](docs/daily.md) 安装 Python 后端，生成 synthetic 样例，执行 Alembic 迁移和官方策略初始化，分别启动 API 和 worker。打开 [策略广场](http://127.0.0.1:8000/#Explore)，注册本地账号后进入 Studio 生成占位策略，或复制已公开的策略，调整参数并提交回测。两条内置示例默认隐藏。刷新页面可恢复最近一次任务，点选净值曲线查看当日持仓与成交。

A 股策略由后台 AKQuant 计算。仓库只提供合成样例生成器。外部行情和原生策略通过环境变量接入，复现报告留在仓库外。CSV、版本与费用约定见[策略接口](docs/strategy-interface.md)。本地 API 契约见 [OpenAPI](backend/oip/api/openapi.yaml)。

## 原型演示

右上角 **Try demo / Log in → Continue as Alex** 进入独立本地演示，退出后可回到后端账号。Alex 的策略、评论与模拟交易仅保存在浏览器中。美股、加密及 Alex 模式使用浏览器合成行情，演示结果不代表真实投资业绩。部分机构标识依赖外部网络。

## 当前实现与 V1 目标

当前候选版本为 **1.0.0-rc1**。本地完成联调和部署演练，服务器上线另行安排。

| 能力 | Alex 演示 | V1 实现状态 |
| --- | --- | --- |
| 账号与社区 | 本地保存 | 独立会话、私有版本、关注、发布快照、撤回、评论和一层回复已接入 |
| A 股回测 | 浏览器合成数据 | AKQuant 与统一成交结算，个人、共享、模拟和 CLI 共用口径 |
| 持仓与跟踪 | 合成模拟记录 | 按日查看成交持仓、盘后补算、模拟账户和次日参考信号 |
| 工作室 | 本地规则演示 | EDIT 编辑、版本对比和生成队列已接入。默认占位生成，真实 AI 与对话待接入 |
| 部署与恢复 | 无 | 本地 Compose、禁网计算、迁移核对、备份恢复及故障演练已验证 |

[试用指南](docs/user-guide.md) · [Linux 部署](docs/deploy.md) · [运维手册](docs/operations.md) · [验收记录](docs/acceptance.md) · [已知问题](docs/known-issues.md)

美股、加密资产及自动进化未接入真实流程。平台不执行实盘交易。

## 仓库内容

| 文件 | 内容 |
| --- | --- |
| [index.html](index.html) | 前端页面、样式和交互逻辑。保留原型演示和中英文、主题切换。 |
| [设计与开发决策](docs/decisions.md) | 12 月 22 日组会后的界面、功能和开发顺序决定，以及待确认事项。 |
| [网站整体设计方案](docs/website-design.md) | 用户场景、导航、权限、策略版本、持仓与数据架构。 |
| [V1 技术方案与工作计划](docs/v1-plan.md) | 功能范围、界面提案、技术选型、服务器迁移准备、建议排期与验收条件。 |
