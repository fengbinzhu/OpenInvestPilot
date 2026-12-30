# 接服务器前的清单

**服务器重新生成全部密钥和密码。** 不沿用开发机、预览或验收环境的值。先确认访问范围和回退负责人，再接入业务数据。命令见[部署指南](deploy.md)和[运维手册](operations.md)。

## 先向组里确认

- 系统版本、CPU 架构与核数、内存、可用磁盘和增长空间，备份放在哪台独立设备，允许停写多久。
- 用什么方式登录，谁有管理员权限，能否安装 Docker Engine 和 Compose，镜像和依赖能否下载。
- 使用自带 MySQL 8.4 还是独立实例。确认版本、专用空库、两个账号的权限、允许的来源、TLS 主机名和 CA。
- 提供一个策略目录样例和配套资料，确认哪些可公开。确认行情挂载位置、更新时刻、交易日历与交付完成标志。
- 谁管理域名、DNS、证书和续期。确认服务器可访问启用的登录渠道、模型接口和发信服务。
- 内测名单、管理员、VPN 或 IP 限制、日志和备份访问者、切换与回退负责人。

## 配置表

以独立的受限 `service.env` 给 Compose 传值。下表中“默认”表示可选。随机值由密码管理器或系统安全随机源独立生成。自管密码和会话密钥各用至少 32 随机字节，可编码为十六进制。服务地址、目录和标识即使不属于密钥也不要提交实际值。

| 名称 | 用途或默认值 | 必填 | 保密 | 提供方 | 生成或取得方式 |
| --- | --- | --- | --- | --- | --- |
| `OIP_SECRET_KEY` | 会话、验证码摘要与登录、退订签名 | 是 | 是 | 运维 | 新随机值 |
| `MYSQL_ROOT_PASSWORD` | 自带库初始化 | 自带库 | 是 | 运维 | 新随机值，已有卷沿用该卷凭据 |
| `MYSQL_PASSWORD` | 应用账号 | 是 | 是 | 运维或 DBA | 随机生成或安全交付 |
| `MYSQL_MIGRATE_PASSWORD` | 仅升级账号 | 是 | 是 | 运维或 DBA | 与应用账号分开生成 |
| `OIP_DB_HOST`、`OIP_DB_PORT`、`OIP_DB_NAME` | 外部库地址、3306、oip | 外部主机必填 | 否 | DBA | 取证书匹配的 DNS 名、端口和专用库名 |
| `OIP_DB_USER`、`OIP_DB_MIGRATE_USER` | 外部应用、升级用户名 | 默认 | 否 | DBA | 默认 oip、oip_migrate，必须分开 |
| `OIP_DB_TLS`、`OIP_DB_CA_FILE` | 外部库默认 verify_identity，CA 为宿主机文件 | 私有 CA 时提供文件 | 否 | DBA | 核对签发链，公有 CA 可用容器系统信任库 |
| `OIP_ENV`、`OIP_COOKIE_SECURE` | 生产模式、仅 HTTPS 会话 | 生产 | 否 | 运维 | production、1 |
| `OIP_IMAGE`、`OIP_SHA` | 镜像标签和版本标识 | 建议 | 否 | 发布人 | 审核过的唯一标签和 Git 提交号 |
| `OIP_CERT_DIR`、`OIP_PORT` | 证书目录、本机 HTTP 端口 8080 | 生产目录 | 私钥保密 | 运维 | 放 fullchain.pem 与 privkey.pem，生产端口固定为 80、443 |
| `OIP_DATA_DIR` | 只读行情根目录 | 是 | 数据受限 | 数据组 | 交付绝对路径，核验权限和日期 |
| `OIP_BENCHMARK`、`OIP_COLUMNS` | 基准和列名映射 | 默认 | 否 | 数据组 | sh.000300 和空 JSON 对象 |
| `OIP_STANDARD_START`、`OIP_TIME_START` | 标准、择时回测起点 | 默认 | 否 | 研究组 | 默认 2020-01-01，择时留空沿用 |
| `OIP_ASOF`、`OIP_REPLAY` | 限制日期、允许管理员回放 | 默认 | 否 | 运维 | 生产留空日期、回放 0 |
| `OIP_WATCH_SECONDS`、`OIP_TIMEOUT`、`OIP_GENERATION_TIMEOUT` | 轮询、计算、生成时限（秒） | 默认 | 否 | 运维 | 60、900、21600，按实测调整 |
| `OIP_DAILY_WORKERS`、`OIP_CHILD_MEMORY_MB` | 盘后并发、本机 Windows 子进程内存 | 默认 | 否 | 运维 | 本机 2、4096 MiB，Compose 固定单槽、4 GiB |
| `OIP_SLIPPAGE_BPS`、`OIP_EQUITY_TOLERANCE`、`OIP_USD_CNY` | 滑点、核算容差、模拟账户汇率 | 默认 | 否 | 研究组 | 5、0.01、7，汇率开户时固定 |
| `OIP_COST_THRESHOLD`、`OIP_SIGNAL_THRESHOLD` | 成本及调仓提示阈值 | 默认 | 否 | 产品组 | 0.05、0.01 |
| `OIP_API_WORKERS`、`OIP_AUTH_LIMIT`、`OIP_MEDIA_TOTAL_MB` | API 进程、同来源每路每分钟认证上限、附件总 MiB | 默认 | 否 | 运维 | 4、30、5120 |
| `OIP_OFFICIAL_DIR`、`OIP_PROFILE_DIR` | 一次性导入源、可选资料目录 | 外部导入指定源 | 内容受限 | 研究组 | 映射只读目录，异构布局用 `--manifest` |
| `OIP_GENERATOR_CMD` | 受信生成器参数数组 | 否 | 不放密钥 | 运维 | 留空使用内置模板 |
| `OIP_PUBLIC_URL` | 浏览器使用的站点根地址 | 邮件、第三方登录和站点校验 | 否 | 域名管理员 | 正式 HTTPS 地址，去掉末尾斜杠 |
| `OIP_MAIL_HOST`、`OIP_MAIL_PORT`、`OIP_MAIL_SECURITY` | 发信服务器、端口和加密 | 邮件 | 否 | 运维 | 默认 587 与 starttls，SSL 常用 465 |
| `OIP_MAIL_USER`、`OIP_MAIL_PASSWORD` | SMTP 凭据 | 同填或同空 | 密码 | 运维 | 仅 API 和 mail |
| `OIP_MAIL_FROM`、`OIP_MAIL_DAILY` | 发件地址、每日全站上限 | 开通时地址必填 | 否 | 域名管理员 | 已验证地址，默认每天 500 封 |
| `OIP_TURNSTILE_SITE`、`OIP_TURNSTILE_SECRET` | 人机验证 | 同填或同空 | SECRET | 域名管理员 | Cloudflare 登记站点主机名，密钥仅 API |
| `OIP_GOOGLE_ID`、`OIP_GOOGLE_SECRET` | Google 登录 | 按渠道成套 | SECRET | 应用管理员 | Google Cloud 的 Web 客户端 |
| `OIP_MICROSOFT_ID`、`OIP_MICROSOFT_SECRET` | Microsoft 登录 | 按渠道成套 | SECRET | 应用管理员 | Entra 应用注册 |
| `OIP_GITHUB_ID`、`OIP_GITHUB_SECRET` | GitHub 登录 | 按渠道成套 | SECRET | 应用管理员 | GitHub OAuth App |
| `OIP_APPLE_ID`、`OIP_APPLE_TEAM`、`OIP_APPLE_KEY_ID`、`OIP_APPLE_KEY` | Apple 登录 | 按渠道成套 | KEY 私钥 | 应用管理员 | Apple Developer 签发，见[登录说明](sign-in.md) |
| `OIP_AI_URL`、`OIP_AI_MODEL`、`OIP_AI_KEY` | 对话和自进化 | 开启时成套 | KEY | 模型负责人 | 服务商签发，先确认源码外发授权 |
| `OIP_AI_DAILY`、`OIP_EVOLVE_DAILY`、`OIP_EVOLVE_EFFORT` | 每用户对话、自进化额度、推理强度 | 默认 | 否 | 产品组 | 100、3、空或 low/medium/high |
| `DATABASE_URL`、`OIP_STRATEGY_DIR`、`OIP_CACHE_DIR`、`OIP_LOG_DIR` | 本机数据库、策略、缓存、日志 | 本机前三项 | URL 及内容 | 运维 | 指定独立库和目录，Compose 已注入连接字段及卷 |
| `OIP_SOURCE_URL`、`OIP_SOURCE_STRATEGY_DIR`、`OIP_SOURCE_DB_TLS`、`OIP_SOURCE_DB_CA` | 离线搬迁或核对的只读源 | 搬迁时前两项 | URL 及内容 | 运维、DBA | 同时点副本，外部 MySQL 源用 verify_identity，按需提供容器内 CA |
| `OIP_TRANSFER_DIR`、`--key-file` | 临时磁盘目录、age 身份文件路径 | 加密需密钥 | 身份文件 | 备份管理员 | Compose 用 /logs，密钥单独生成后只读挂载，见[恢复手册](operations.md) |

以下变量不用填入生产配置。

| 名称 | 用途 | 必填 | 保密 | 提供方 | 生成或取得方式 |
| --- | --- | --- | --- | --- | --- |
| `OIP_DB_EXTERNAL`、`OIP_DB_PASSWORD`、`OIP_DB_CA`、`OIP_APP_PASSWORD`、`OIP_MIGRATE_PASSWORD`、`MYSQL_DATABASE`、`MYSQL_PWD`、`WEB_CONCURRENCY` | 容器内连接与进程设置 | 自动 | 密码 | Compose | 从上表映射，MYSQL_PWD 只由初始化和探针临时传给 MySQL 客户端 |
| `OIP_OFFLINE`、`OIP_CHILD`、`OIP_DISPATCH`、`OIP_HEARTBEAT` | 隔离、调度、心跳 | 自动 | 否 | 程序 | 按角色注入 |
| `OIP_TEST_DATABASE_URL`、`OIP_TEST_PROJECT`、`OIP_TEST_PORT`、`OIP_TEST_AI`、`OIP_TEST_OVERRIDE`、`OIP_REFERENCE_DIR`、`OIP_UI_BROWSER` | 一次性验收数据库、项目、端口、假接口、对照数据、浏览器 | 按测试 | URL 及数据 | 验收人 | 新建隔离项目，见[验收记录](acceptance.md) |

## 切换与回退

1. 固定版本，记录旧镜像、项目名、卷和配置。停写，备份并在新卷试恢复，确认密钥另存。保留原卷。
2. 在新项目配置数据库、证书、行情和独立密钥，检查 Compose，构建并升级空库。迁移时先导入和核对再启动服务。全新安装再登记模板。
3. 域名确定后配置 DNS、证书续期、HTTPS 和 `OIP_PUBLIC_URL`。在 Google 后台登记 **`<OIP_PUBLIC_URL>/api/auth/google/callback`**，其他渠道逐一按[第三方登录](sign-in.md)设置。重启 API，实测回调、登录限速、安全 Cookie 和退出。
4. 开通邮件前验证发件域名、SPF、DKIM、DMARC，开放 SMTP 出站端口，按[部署指南](deploy.md)填写测试收件人试发。实测验证码、找回、邮件开关和两种退订。启用 Turnstile 前核对允许的域名、HTTPS 443 出站和异常时的重试提示。
5. 检查 migrate 退出码 0、常驻服务 healthy、端口、禁网 worker、应用账号权限、版本号、有效日和 pending。测试登录、回测、论坛、模拟账户、盘后与获准启用的外部服务，再向内测名单开放。
6. 任一关键检查失败就保持停写。切回原入口、原镜像、原配置和配套原卷，复核健康与净值。若新站已收写入，先封存增量并让负责人决定如何对账，禁止直接覆盖旧库或丢弃新写入。
