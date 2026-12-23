# Linux 部署指南 · 1.0.0-rc1

适用于受控试用环境。先读[已知限制](known-issues.md)，用合成数据完成[验收](acceptance.md)。正式域名、证书、行情交付权限及对外开放范围由负责人确认。不要在验收环境存放业务资料。

## 主机和目录

使用支持 Linux 容器的 Docker Engine、Compose v2（本次验证 v2.39.2，需支持 !override）、Git、OpenSSL、curl。确认镜像可拉取、时钟同步，防火墙只向预期用户放行 80/443，限制 Docker 权限。主机须有足够空间同时保存策略、运行产物、缓存和两份备份。计算容器上限 4 GiB、2 核；给 MySQL 与系统另留资源。

- /srv/oip/app 放审核过的代码版本，命令均在此目录执行。不要把主机凭据写进仓库。
- /srv/oip/market 放完整只读行情，格式见[策略接口](strategy-interface.md)。UID 10001 需有读取权限。
- /srv/oip/private 放审核过的外部模板和资料，只在一次性导入命令中挂载。
- /srv/oip/certs 放 fullchain.pem、privkey.pem，私钥只允许部署人员和 nginx 容器用户读。先核实镜像中 nginx 的 UID/GID，避免设为全局可读。
- /srv/oip/backup 是离线备份暂存目录，允许 UID 10001 写入，限制其他用户访问。配置文件 /srv/oip/service.env 仅部署用户可读。

数据库使用 database 卷。strategies 卷保存策略和各版本的 runs 结果子目录，二者同步备份。cache 卷可重建。日志使用 logs 与 workerlogs 卷。inbox、outbox 用于单任务交接，不作为恢复源。保持 Compose 项目名不变，避免误接空卷。

## 配置和构建

以下命令只用于首次生成配置。已有环境禁止重新生成数据库密码。生产环境不要叠加 deploy/acceptance.yml。

```bash
cd /srv/oip/app
umask 077
test ! -e /srv/oip/service.env && cat > /srv/oip/service.env <<EOF
MYSQL_ROOT_PASSWORD=$(openssl rand -hex 32)
MYSQL_PASSWORD=$(openssl rand -hex 32)
OIP_SECRET_KEY=$(openssl rand -hex 32)
OIP_ENV=production
OIP_COOKIE_SECURE=1
OIP_SHA=$(git -c safe.directory=* rev-parse HEAD)
OIP_DATA_DIR=/srv/oip/market
OIP_CERT_DIR=/srv/oip/certs
OIP_STANDARD_START=2020-01-01
OIP_WATCH_SECONDS=60
OIP_TIMEOUT=900
OIP_GENERATION_TIMEOUT=21600
OIP_REPLAY=0
OIP_AUTH_LIMIT=30
OIP_API_WORKERS=4
EOF
dc() { docker compose -p oip --env-file /srv/oip/service.env -f deploy/docker-compose.yml -f deploy/production.yml "$@"; }
dc config -q
dc build api
```

第三方登录可在上线后再开启，设置见[第三方登录](sign-in.md)。

生产模式强制安全 Cookie。MySQL 连接由 Compose 注入，使用随机十六进制密码避免 URL 转义问题。新版本构建前更新 OIP_SHA。不要输出完整的 compose config 或容器环境。启用 AI 对话时，在 `service.env` 中补充 `OIP_AI_URL`、`OIP_AI_KEY` 和 `OIP_AI_MODEL`，见 [AI 对话](ai-chat.md)。API 和 evolve 容器需要能访问该地址。nginx 监听 HTTP 并跳转 HTTPS，静态页和 web 目录以只读方式直接提供，/api 转发到内部 API。MySQL 和 API 不发布主机端口。跨主机数据库另配受信 TLS 和访问控制。

## 首启、导入和管理员

新库执行以下命令。迁移已有数据时只执行 build 和 mysql 启动，然后按[迁移与恢复流程](operations.md)导入核对，不能提前 seed。

```bash
dc up -d --wait mysql
dc run --rm --no-deps api python -m alembic -c backend/alembic.ini upgrade head
dc run --rm --no-deps api python -m alembic -c backend/alembic.ini check
dc run --rm --no-deps api python scripts/seed_official.py
dc run --rm --no-deps api python -m oip.admin local_operator --create
dc run --rm --no-deps -v /srv/oip/private:/import:ro -e OIP_OFFICIAL_DIR=/import/strategy -e OIP_PROFILE_DIR=/import/profiles api python scripts/seed_official.py --source /import/strategy
dc up -d --wait
dc ps -a
dc exec -T daily python -m oip.daily run
```

没有外部文件时跳过 /import 命令。导入前确认目录内只有允许展示的策略及资料，官方名称与资料对访客可见，代码默认关闭。内置模板默认隐藏。管理员命令交互式读取密码；已有用户去掉 --create 即可授权，--revoke 撤销。migrate 为一次性任务，正常状态为退出码 0。其余六个常驻服务应为 healthy。用实际域名检查 /api/health 和 /api/version，核实 asof、pending 与提交 SHA。

## 盘后调度和隔离

daily 默认运行 watch。组内完整交付数据后由 watch 轮询处理，生产留空 OIP_ASOF。若改用定时调度，停止 watch，确保 queue 和 worker 在线，并在部署账号的 crontab 设置以下任务。按服务器时区调整时间，示例为工作日 18 时。

```cron
0 18 * * 1-5 cd /srv/oip/app && /usr/bin/docker compose -p oip --env-file /srv/oip/service.env -f deploy/docker-compose.yml -f deploy/production.yml run --rm --no-deps daily python -m oip.daily run
```

queue 连接数据库，daily 与它共享调度锁。两者把单次请求和当前版本文件写入 inbox。计算 worker 以 UID 10001 运行，禁网、只读根文件系统，行情与 inbox 只读，临时工作目录在 /tmp，独立缓存、日志与输出可写。计算子进程不持有数据库凭据和会话密钥。计算容器不挂载 .env、仓库目录、数据库、策略总目录或 Docker 套接字。单个 worker 复用容器，每次任务另起子进程。不要横向复制使用同一交接卷的计算容器。
