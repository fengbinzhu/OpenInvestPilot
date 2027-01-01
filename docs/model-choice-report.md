# OpenInvestPilot 自选大模型验收报告

分支 `feat/model-choice`，从已验收的 `feat/market-charts` 提交 `79777be` 建立。所有提交只在本机，未推送、未开 PR、未启动正式站、未连接 RDS。只更新了 `127.0.0.1:8790` 预览。未读取或改动 `/pan1/web/service.env`，其中的发布版本、镜像和所有配置保持原样。

## 提交与功能

| 本地提交 | 范围 |
| --- | --- |
| `83fb617` | 模型账户、授权、连接、用量和额度流水的迁移，平台配置校验，并发预留、结算、退回、全站上限 |
| `720ea7d` | 个人连接认证加密、服务商协议、OpenRouter 授权、选择持久化、聊天与多轮进化共用选择 |
| `4ea8586` | 获取用户行锁后刷新旧账户的余额，8 路并发首次领取只写一条流水 |
| `51b89b5` | 双语模型选择与管理、配额和管理员入口、隐私说明、中文字体及离线浏览器测试 |
| `c60a14c` | 主机配置检查、预览隔离及同步工具、Compose 变量隔离和部署备份文档 |

1. 平台模型支持 GLM-5.3 Flash 与 Qwen4 35B，接口原名分别为 `glm-5.3-flash` 与 `qwen4:35b`。显式设置两项的配置示例见下文。旧配置无列表时只给出默认项。服务端检查默认项属于列表，拒绝越权名称。
2. 用户可在账户的“模型”页连接 OpenAI、OpenRouter、Anthropic、Kimi 中国站、Kimi 国际站及自定义 OpenAI 兼容接口。保存时只查询模型列表，不发起付费生成。无法列出模型时可手填并标为“未验证”。错误凭据、证书错误、非法地址和重定向会被拒绝。仅 OpenRouter 增加授权入口，使用 S256、一次性状态、发起浏览器和原会话绑定，服务端加密保存的验证串有效期 5 分钟。
3. 选择保存在账号中，聊天、改代码、修复和新进化任务共用。跨设备变更由请求携带的选择版本校验。旧草稿遇到版本变化时提示用户核对。进化只固定服务商、连接编号和模型名，不保存凭据。切换不改变旧任务。连接被替换、删除、失效或额度不足时停止并保留完成轮次。调用失败不自动换模型。
4. 个人密钥由独立主密钥用 AES-256-GCM 加密，绑定用户、服务商、连接编号和地址。接口只显示末四位，删除账号会级联清理。主密钥为空时个人模型关闭。首次选择需确认将对话和当前代码发送给所选服务商。未公开的官方策略仍受权限、版本和粘贴内容检查。自定义接口只接受公网 HTTPS 443，校验全部解析结果并固定连接 IP，保留原域名的 TLS 校验。禁用代理继承和重定向，限制解析、请求时间及响应大小。
5. 额度开关默认关闭，继续执行每人每日限制。开启时已有注册用户补发一次，新注册用户首次获得初始额度，访客不发放。默认 2,000 credit，每 credit 对应 10 token。仅平台请求扣额度，输入与输出都计费。每次上游请求单独预留并结算，包含修复与进化重试。缺失用量时保守估算并标记，失败且无输出退回，部分输出中断按已知用量计费。全站平台调用上限独立生效，上海时间每日零点重置。管理员用账户编号调整并查看流水。
6. 工作台输入框旁提供模型选择，账户内每个服务商一行。使用中、已连接、未连接和失效状态有区分。断开连接需要确认。模型管理面板和个人列表按需加载。首屏与策略广场不新增个人模型请求。隐私正文继续供独立网址和旧链接共用，补充了所选服务商的数据处理和授权说明。
7. 生产 Compose 只把模型凭据交给 API 和进化服务。预览由独立文件配置。用户授权执行的命令见后文，临时配置和模拟服务的测试不代表真实服务已接通。

## 自选模型验证

| 项目 | 实测结果 |
| --- | --- |
| Ruff、格式与脚本 | `ruff check` 通过，189 个 Python 文件通过格式检查，站点 JS 语法与新增主机脚本语法通过 |
| SQLite 完整套件 | 544 项通过，194.69 秒 |
| MySQL 8.0.36 完整套件 | 544 项通过，201.22 秒。仅使用禁用网络的临时容器和本机套接字 |
| 浏览器完整套件 | 27 项通过，334.73 秒。含模型设置、手机深色、键盘、断开确认、管理员、账户切换与进化入口 |
| 并发复核 | 独立 MySQL 临时库再跑 3 轮，每轮 6 项通过。并发首次领取只写 1 条发放流水，竞争预留不超支，同一笔退款只执行一次，授权回调并发仅成功一次 |
| 迁移 | SQLite、MySQL 都通过从空库升级、回到 base、再升级及 `alembic check`。预览副本还通过 `adc124ff650b → aa0102dae157 → adc124ff650b → aa0102dae157`，每步双向比较原 29 张业务表 |
| 主机与 Compose | 两套 Compose 的 12 组正反配置各通过 12 组。测试临时配置的新旧格式、特殊字符、权限、链接、并发修改、分离主密钥及不覆盖现有值 |
| 安全与服务商 | 通过本地协议模拟验证 401、429、超时、空列表、模型不存在、流中断、末段截断、密钥回显与不可跨账号使用。临时 TLS 服务验证固定 IP、原域名校验及错误主机名拒绝。私网、云元数据、重定向、混合解析、DNS 重绑定、PKCE 错误状态、超时和重放均被拒绝 |
| 策略回归 | 28/28 净值、持仓、成交逐项与原基线相同，累计净值 40,712 点、每日持仓 40,712 份、成交 263,646 笔。全区间指标、信号、版本和发布日期一致，官方代码公开数 0 |

两套后端各有一条 Starlette 关于测试客户端使用 HTTPX 的弃用警告，无跳过或失败。工作台进化的浏览器用例模拟任务响应，进化后台、模型固定、换钥、删除、失效、额度耗尽和保留已完成轮次另外在两套数据库中直接验证。

### 预览和截图

- 本地预览切换至 `c60a14c`。升级前备份 `/pan1/web/backups/model-choice-20270101-203704`，SQLite 完整性检查和 881 个项目文件逐个比对通过。迁移后原 29 表保持一致，重启后复核 16 张核心表。未配置 `preview-ai.env`，健康检查正常，AI 关闭，匿名模型接口返回 401 且禁止缓存。
- 本机预览验收通过 38 个布局、28 个策略详情和 4 个打印场景。行情截至 2026-12-31。独立隐私与条款及旧链接的中英文、深浅色、禁用脚本测试通过。
- 模拟环境截图在 `/pan1/web/runtime/model-choice/ui/`，包括 `models-zh-light.png`、`models-en-dark-360.png`、`models-compact-360.png`。

## 采用的官方接口资料

| 服务 | 连接方式和核对资料 |
| --- | --- |
| OpenAI | `api.openai.com/v1`，Bearer，使用[模型列表](https://developers.openai.com/api/reference/resources/models/methods/list/)、[Chat Completions 与可选参数](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create/)、[流式响应](https://developers.openai.com/api/docs/guides/streaming-responses)。只向明确支持的模型传入思考强度 |
| OpenRouter | `openrouter.ai/api/v1`，Bearer，使用[需鉴权的 models/user](https://openrouter.ai/docs/api_reference/models)、[聊天接口](https://openrouter.ai/docs/quickstart)、[流式格式](https://openrouter.ai/docs/api_reference/streaming)。[官方 PKCE](https://openrouter.ai/docs/guides/overview/auth/oauth) 从授权页返回后，由服务端向 `/api/v1/auth/keys` 换取凭据 |
| Anthropic | `api.anthropic.com/v1`，Bearer 和 `anthropic-version` 为 `2026-10-21`。使用原生[模型列表](https://platform.claude.com/docs/en/api/models/list)、[Messages](https://platform.claude.com/docs/en/api/messages/create) 和 [SSE 事件](https://platform.claude.com/docs/en/build-with-claude/streaming)，以 `message_stop` 确认结束。参见[接口版本说明](https://platform.claude.com/docs/en/api/migration-2026-10-21) |
| Kimi 中国站 | `api.moonshot.cn/v1`，Bearer，[模型列表](https://platform.kimi.com/docs/api/list-models)、[聊天、流式正文和用量](https://platform.kimi.com/docs/api/chat) |
| Kimi 国际站 | `api.moonshot.ai/v1`，Bearer，[模型列表](https://platform.kimi.ai/docs/api/list-models)、[聊天和流式格式](https://platform.kimi.ai/docs/api/chat)。两站独立连接 |
| 自定义 | 使用用户提供的公网 HTTPS 443 基址，Bearer，查询 `/models`，调用 `/chat/completions`。按 OpenAI 兼容格式解析正文和流结束标记。参考 [OWASP 出站请求防护](https://cheatsheetseries.owasp.org/cheatsheets/Server_Side_Request_Forgery_Prevention_Cheat_Sheet.html) 与 [HTTPX 的 TLS 主机名扩展](https://www.python-httpx.org/advanced/extensions/) |

## 接下来由配置持有人执行

目前无需改正式站版本或镜像。未配置 `preview-ai.env` 时预览保持 AI 关闭。以下步骤仅在准备好接入模型时执行，可能产生上游费用。不要把密钥发到聊天或放进命令参数。

1. 在现有受限编辑器中核对 `/pan1/web/service.env` 的平台地址 `OIP_AI_URL` 与平台密钥 `OIP_AI_KEY`，设置以下非敏感字段。保留现有其余内容。先保存并关闭编辑器，避免与生成工具写入冲突。

   ```dotenv
   OIP_AI_MODEL=glm-5.3-flash
   OIP_AI_MODELS=glm-5.3-flash,qwen4:35b
   OIP_AI_CREDITS_ENABLED=0
   OIP_AI_INITIAL_CREDITS=2000
   OIP_AI_TOKENS_PER_CREDIT=10
   OIP_AI_SITE_DAILY=0
   ```

2. 如要在正式配置中启用个人模型，用第一条工具命令补全独立主密钥。已有非空主密钥不会覆盖。第二条工具命令仅显示各组配置状态。第三条只同步 AI 相关字段到权限 600 的预览文件，并单独生成或保留预览主密钥。数据库、邮件、会话和正式主密钥均不会同步。配置检查若有错误，先处理错误再继续。下列命令不会启动正式站。

   ```sh
   cd /pan1/web
   ./tools/generate-ai-vault.sh
   ./tools/check-env.py
   ./tools/sync-preview-ai.sh
   ./preview-stop.sh
   ./preview-start.sh
   ```

3. 通过原有访问方式打开本机预览，用注册账号进入“账户 → 模型”。先确认平台两项，按需连接个人服务，确认发送范围后在工作台选择。接入后首次真实发送由配置持有人决定。OpenRouter 需在正确站点发起授权，回调路径为 `/api/ai/openrouter/callback`。
4. 将两套主密钥分别放入受控密钥库，和数据库备份、备份解密密钥分开保管。丢失后不能解密原有个人连接，用户需重新填写或授权。RDS 数据库备份不含策略和上传文件，继续使用既有全站备份脚本。主机工具与参数见 `docs/deploy.md`，恢复要求见 `docs/operations.md`。

## 未验证与边界

- 未真实调用 GLM-5.3 Flash、Qwen4 35B、OpenAI、OpenRouter、Anthropic、Kimi 中国站和国际站或外部自定义服务。未做真实 OAuth 跳转、真实计费和公网证书链验证。测试使用本地模拟服务和临时证书。
- 未执行接触实际 `service.env` 的生成、检查或同步命令。只在隔离临时文件上演练，未验证用户现有配置的有效性。预览与正式站的主密钥不能共用。
- 未连接 RDS，未启动正式站，未向外部发送邮件。生产 Compose 只校验结构和变量分配，未在生产环境启动验证。

## 验收修复

原自选模型报告提交为 `f4541a8`。以下改动在同一分支追加，保留之前的提交。

| 本地提交 | 修复与回归 |
| --- | --- |
| `98d4c49` | 鼠标和触屏向右拖查看更早的行情，向左回到较新行情。按住时插入历史数据仍保持可见时间和指针对应的时间。实测触发 `before` 请求，覆盖滚轮、双指、方向键、翻页及首尾键。无障碍说明已同步中英文。 |
| `c712eab` | 行情、持仓、成交、调仓信号、模拟账户和邮件共用名称。三个临时简称仅在代码和源名称同时匹配时补齐，其余除权标记只去前缀。兼容旧目录和历史快照，名称变更即刷新缓存，价格和成交量文件未重建。 |
| `68d90a6` | 输入名称或代码时忽略空格、全半角和大小写。当前市场没有匹配才切到另一市场，保留输入。浏览器实际延迟旧请求并在新结果之后返回，结果和标签保持一致。 |
| `fd349fb` | 首页和无脚本版版权年份为 2027。工作台日线提示与模板市场用语统一为 A股和A股ETF，中英文同步，更新两款站内界面字体。 |

| 复验 | 结果 |
| --- | --- |
| SQLite 完整套件 | 547 项通过，203.72 秒 |
| MySQL 8.0.36 完整套件 | 547 项通过，204.61 秒 |
| 浏览器完整套件 | 28 项通过，345.76 秒 |
| 静态检查 | Ruff、189 个文件格式检查、前端脚本语法、补丁空白检查通过 |
| 28 条策略 | 逐策略比对净值、持仓和成交，每类 28/28 相同。累计 40,712 个净值点、40,712 份持仓、263,646 笔成交。日期、版本、全区间指标和信号保持一致。 |

- 预览切换前备份 `/pan1/web/backups/model-acceptance-20270101-205658`，核对项目文件 881 个。切换至 `fd349fb` 后迁移状态正常，双向核对 35 张业务表，重启后再次核对 22 张核心表。保留账号与数据，官方代码公开数仍为 0。
- `127.0.0.1:8790` 匿名验证通过 38 个布局、28 个详情和 4 个打印场景。无脚本首页及独立隐私和条款页通过。保留原行情目录，发布日期为 2026-12-31。7 组真实检索及对应价格页、缓存校验均通过，包含“茅台”“万科”“万科A”“深振业A”和三处除息简称。浏览器在 1366 和 360 像素复核跨市场搜索。
- 测试用 `oip-meeting-0101-db` 已停止并移除，通过 Docker 列表核对不存在。未使用正式数据库。触摸测试使用 Chromium 的触摸事件，未在实体手机和其他浏览器内核上验证。上述真实模型服务及生产环境仍未验证。
