# OpenInvestPilot

[在线演示](https://openinvestpilot.ai/) · [网站整体设计](docs/website-design.md) · [V1 技术方案与工作计划](docs/v1-plan.md)

OpenInvestPilot 是面向普通投资者的量化策略社区。你可以在策略广场挑选一条策略，查看它在不同交易日的持仓，复制到工作台调整参数，再比较回测结果。

## 本地运行

按 [Windows 开发指南](docs/dev-setup.md)和[盘后回放指南](docs/daily.md) 安装 Python 后端，生成 synthetic 样例，执行 Alembic 迁移和官方策略初始化，分别启动 API 和 worker。打开 [策略广场](http://127.0.0.1:8000/#Explore)，注册本地账号后进入 Studio 生成占位策略，或复制已公开的策略，调整参数并提交回测。两条内置示例默认隐藏。刷新页面可恢复最近一次任务，点选净值曲线查看当日持仓与成交。

A 股策略由后台 AKQuant 计算。仓库只提供合成样例生成器。外部行情和原生策略通过环境变量接入，复现报告留在仓库外。CSV、版本与费用约定见[策略接口](docs/strategy-interface.md)。本地 API 契约见 [OpenAPI](backend/oip/api/openapi.yaml)。

默认使用用户名和密码注册。开通[邮箱和登录服务](docs/sign-in.md)后可验证邮箱、找回密码和订阅换仓邮件。人机验证可单独配置。非 Compose 部署另启 `python -m oip.mail` 投递换仓邮件。

## 当前实现与 V1 目标

当前候选版本为 **1.0.0-rc1**。本地完成联调和部署演练，服务器上线另行安排。

| 能力 | V1 实现状态 |
| --- | --- |
| 账号与社区 | 用户名、邮箱或第三方登录、独立会话、私有版本、关注、发布快照与撤回 |
| 论坛 | 登录后可发帖、回复、点赞和附图。公开策略详情页可按热门或最新查看相关帖子 |
| A 股回测 | AKQuant 与统一成交结算，个人、共享、模拟和 CLI 共用口径 |
| 持仓与跟踪 | 按日查看成交持仓、盘后补算、模拟账户、次日参考信号、站内提醒和可选的换仓邮件 |
| 工作室 | 整份代码编辑、版本对比和生成队列已接入。AI 对话已接入，配置[模型服务](docs/ai-chat.md)后启用，并支持[自进化模式](docs/evolution.md)。生成任务仍为占位 |
| 部署与恢复 | 本地 Compose、禁网计算、迁移核对、备份恢复及故障演练已验证 |

[试用指南](docs/user-guide.md) · [Linux 部署](docs/deploy.md) · [账号和登录](docs/sign-in.md) · [运维手册](docs/operations.md) · [验收记录](docs/acceptance.md) · [已知问题](docs/known-issues.md)

目前只支持 A 股，美股和加密资产尚未开发。平台不执行实盘交易。

## 仓库内容

| 文件 | 内容 |
| --- | --- |
| [index.html](index.html)、[web/](web) | 前端页面骨架，以及按页面划分的脚本和样式。支持中英文和主题切换。 |
| [设计与开发决策](docs/decisions.md) | 12 月 22 日组会后的界面、功能和开发顺序决定，以及待确认事项。 |
| [数据库表结构](docs/database.md) | 表关系图、字段说明、敏感数据保护，以及上线前待处理的安全问题。 |
| [网站整体设计方案](docs/website-design.md) | 用户场景、导航、权限、策略版本、持仓与数据架构。 |
| [V1 技术方案与工作计划](docs/v1-plan.md) | 功能范围、界面提案、技术选型、服务器迁移准备、建议排期与验收条件。 |
