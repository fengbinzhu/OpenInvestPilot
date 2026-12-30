# Linux 部署指南 · 1.0.0-rc1

先完成[服务器清单](server-checklist.md)，阅读[已知限制](known-issues.md)和[验收记录](acceptance.md)。适用范围是受控试用。正式域名、证书、外部数据授权与开放范围由负责人确认。

本地用 Docker Desktop 的 Linux 容器验证了下述 Compose 组合、升级、服务和转储流程。**本页 Bash 函数、`/srv` 路径、正式 80/443、密码生成、管理员交互、旧卷改权和定时任务是服务器示例，未在目标主机执行**。实际本地命令见验收记录。不要将 `deploy/acceptance.yml` 用于生产。

## 准备

使用 Docker Engine 和 Compose v2，需支持卷的 `subpath`、`!reset` 和 `!override`。本地验证版本为 28.3.3 和 2.39.2。检查镜像源、时钟、磁盘、网络和 Docker 权限，只向获准访问者开放 80/443。为 4 GiB、2 核的 worker 另留数据库、应用和系统资源。

| 位置 | 内容和权限 |
| --- | --- |
| `/srv/oip/app` | 审核后的代码，在此执行命令 |
| `/srv/oip/service.env` | 仅部署人可读。配置项、默认值及来源见[清单](server-checklist.md) |
| `/srv/oip/market` | 完整行情，UID 10001 只读，见[数据接口](strategy-interface.md) |
| `/srv/oip/private` | 经审核的外部策略及资料，仅导入时只读挂载 |
| `/srv/oip/certs` | fullchain.pem 和 privkey.pem，私钥仅部署人及 nginx 用户可读 |
| `/srv/oip/backup`、`/srv/oip/keys` | UID 10001 可写的备份暂存区和单独保管的只读密钥。不要将两者一起归档 |

自带 MySQL 使用 database 卷。strategies 卷含源码、运行结果、论坛附件和自进化文件，须与数据库同时备份。cache 可重建，logs、workerlogs 保存日志，inbox、outbox 只做任务交接。离线工具在 logs 卷暂存数据，空间要求见[运维手册](operations.md)。固定项目名并记录对应卷。

## 两种数据库方式

**默认自带 MySQL 8.4**。只有新数据卷初始化时才执行 `deploy/init-mysql.sh`。服务用不同密码登录，计算 worker 不持有数据库凭据。

| 使用者 | 默认账号 | 专用库权限 |
| --- | --- | --- |
| migrate（Alembic 升级、初始模板） | oip_migrate | SELECT、INSERT、UPDATE、DELETE、CREATE、ALTER、DROP、INDEX、REFERENCES |
| API、queue、daily、evolve、mail 及逻辑导入导出 | oip | SELECT、INSERT、UPDATE、DELETE |

自带服务只挂在 internal 网络。六个客户端只读挂载数据库卷的 `ca.pem` 单个文件，TLS 仅信任本卷生成的 CA。[MySQL 自动证书](https://dev.mysql.com/doc/refman/8.4/en/creating-ssl-rsa-files-using-mysql.html)没有 Compose 服务名，故此模式只校验该专用 CA。老卷缺少该文件时请先由 DBA 修复证书配置。不要向应用挂载整个数据库卷。

**独立 MySQL**。叠加 `deploy/external-mysql.yml`，自带 mysql 服务及其启动依赖被移除，六个数据库客户端接入 db_out 网络，worker 保持 `network_mode: none`。由 DBA 准备专用库、账号和可验证的服务端证书，启动前等数据库就绪。填写 `OIP_DB_HOST`、端口、库名、两个用户名和对应的 `MYSQL_PASSWORD`、`MYSQL_MIGRATE_PASSWORD`。外部模式不需要 root 密码。密码原样放入 Compose 环境文件，含 `$`、`#` 或空格时使用单引号，按 Compose 语法转义其中的单引号。连接由 SQLAlchemy 分字段构造，无需 URL 编码。

默认 `OIP_DB_TLS=verify_identity`，同时验证证书链与主机名。系统信任的证书可留空 `OIP_DB_CA_FILE`，私有 CA 填主机上可读的 PEM 文件绝对路径，容器内只读。生产模式拒绝未验证的外部连接，包括 migrate。仅在隔离开发环境可显式设为 `disabled`。外部 MySQL 也应强制加密并限制客户端来源。

### 已有卷和外部库授权

先停写并备份，核实用户、已有角色和其他消费者。以下 **DBA 手工 SQL 模板** 未在目标服务器执行。只对平台独占的账号执行，替换库名、来源范围和密码占位符，避免把密码留在命令行、终端历史或日志。示例假定旧卷已有 `oip` 且密码沿用。全新外部库先创建两个用户。若升级账号已存在，保留其密码并清除不需要的旧授权。检查角色、代理和全局权限，禁止与其他业务共用。

```sql
-- 仅在 DBA 尚未创建专用库时执行。
CREATE DATABASE oip CHARACTER SET utf8mb4;
-- 仅在应用账号尚不存在时执行。
CREATE USER 'oip'@'%' IDENTIFIED BY '<应用密码>';
-- 仅在升级账号尚不存在时执行。
CREATE USER 'oip_migrate'@'%' IDENTIFIED BY '<升级密码>';
-- 旧版官方镜像曾授予应用账号全部库权限。
REVOKE ALL PRIVILEGES, GRANT OPTION FROM 'oip'@'%';
GRANT SELECT, INSERT, UPDATE, DELETE ON oip.* TO 'oip'@'%';
GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, ALTER, DROP, INDEX, REFERENCES
  ON oip.* TO 'oip_migrate'@'%';
-- 外部库另执行以下两行。
ALTER USER 'oip'@'%' REQUIRE SSL;
ALTER USER 'oip_migrate'@'%' REQUIRE SSL;
SHOW GRANTS FOR 'oip'@'%';
SHOW GRANTS FOR 'oip_migrate'@'%';
```

## 构建和首启

以下为自带库首次配置示例。已有环境不能重新生成数据库密码。保持受限环境文件在仓库外。发布新版本时换用新镜像标签并更新提交号，保留旧标签供回退。

```bash
cd /srv/oip/app
umask 077
test ! -e /srv/oip/service.env && cat > /srv/oip/service.env <<EOF
MYSQL_ROOT_PASSWORD=$(openssl rand -hex 32)
MYSQL_PASSWORD=$(openssl rand -hex 32)
MYSQL_MIGRATE_PASSWORD=$(openssl rand -hex 32)
OIP_SECRET_KEY=$(openssl rand -hex 32)
OIP_ENV=production
OIP_COOKIE_SECURE=1
OIP_SHA=$(git rev-parse HEAD)
OIP_IMAGE=oip-release:$(git rev-parse --short HEAD)
OIP_DATA_DIR=/srv/oip/market
OIP_CERT_DIR=/srv/oip/certs
EOF
dc() { docker compose -p oip --env-file /srv/oip/service.env -f deploy/docker-compose.yml -f deploy/production.yml "$@"; }
# 使用外部库时，改用下面的函数并配置外部库字段。
# dc() { docker compose -p oip --env-file /srv/oip/service.env -f deploy/docker-compose.yml -f deploy/external-mysql.yml -f deploy/production.yml "$@"; }
dc config -q
dc build api
dc up -d --wait mysql  # 外部库跳过
dc run --rm --no-deps -T migrate python -m alembic -c backend/alembic.ini upgrade head
dc run --rm --no-deps -T migrate python -m alembic -c backend/alembic.ini check
```

**迁移或恢复时在此停下**，按[运维手册](operations.md)使用未 seed 的空库和空策略卷。新安装或核对通过后再执行下述操作。不要打印完整 Compose 配置或容器环境。

```bash
dc up -d --wait
dc ps -a
dc run --rm --no-deps api python -m oip.admin local_operator --create
dc exec -T daily python -m oip.daily run
```

migrate 自动升级并登记内置模板，正常退出码为 0。自带库有八个常驻服务，外部库有七个，均应 healthy。已有用户授权去掉 `--create`，撤销用 `--revoke`。核对 `/api/health`、`/api/daily` 和 `/api/version` 的有效日、待补日期和提交号，检查 HTTPS 跳转与 Cookie。对照[账号和登录](sign-in.md)及 [AI 对话](ai-chat.md)按需启用服务。

### 邮件和人机验证

未设置 `OIP_MAIL_HOST` 时保留用户名注册。开通前在发信服务商验证发件域名，按服务商提供的记录配置 SPF、DKIM 和 DMARC，检查发件域对齐。先用受控邮箱验证收件、垃圾邮件分类和邮件原文中的认证结果，确认服务商会给[一键退订的两个邮件头](https://www.rfc-editor.org/rfc/rfc8058.html)签 DKIM。参考[邮件发件人指南](https://support.google.com/a/answer/81126?hl=zh-Hans)。

```dotenv
OIP_PUBLIC_URL=https://openinvestpilot.ai
OIP_MAIL_HOST=smtp.example.net
OIP_MAIL_PORT=587
OIP_MAIL_SECURITY=starttls
OIP_MAIL_FROM=no-reply@openinvestpilot.ai
OIP_MAIL_DAILY=500
```

另在受限配置里同时填写 `OIP_MAIL_USER`、`OIP_MAIL_PASSWORD`，无认证中继可同时留空。API 和 mail 要能出站访问服务商的 SMTP 端口，通常为 587（`starttls`）或 465（`ssl`），两种方式都验证证书和主机名。生产仅允许本机回环地址用 `none`。日限额按 UTC 统计。调整发信配置后重新创建 api、mail 和 daily，再重启 nginx。

```bash
dc up -d --no-deps --force-recreate api mail daily
dc restart nginx
read -r -p '测试收件地址 ' recipient
dc exec -T mail python -m oip.mail --test "${recipient:?必须填写收件人}" --lang zh
```

试发命令只确认 SMTP 接收，还需检查实际送达。收件服务商的一键退订要能访问公开 HTTPS 的 `/api/mail/unsubscribe`。仅此 POST 可省略 `X-OIP`。人机验证另在 Cloudflare 登记站点主机名，按[登录设置](sign-in.md)同时填写两项密钥，允许 API 和浏览器出站访问 HTTPS 443。

### 网页静态资源

`index.html` 和 `web/` 随同一版本发布。保留 `web/fonts/` 的目录结构、文件名和许可文件，部署时无需下载或编译字体。仅预加载 Geist，字体不可用时浏览器使用系统后备字体。

本地服务和两份 nginx 配置均以 `font/woff2` 提供字体。带内容哈希的 WOFF2 使用 `Cache-Control: public, max-age=31536000, immutable`。`fonts.css`、其他网页文件和首页使用 `no-cache`，每次访问都要校验。检查 HTTP 或 HTTPS 响应时确认 `X-Content-Type-Options: nosniff` 仍在。

## 先检查再导入

默认发现方式沿用 `time/*.py`、`cross/*.py`、根目录 Python 文件、一级子目录的 `strategy.py` 和父目录 `strategy_*.py`。父目录也要受信任。可用 `OIP_PROFILE_DIR` 另给同名 JSON 资料。`--check` 只读静态校验，不连接数据库，不安装、不执行策略。逐项列出 OK、SKIP 及原因、ERROR 与行号。没有有效策略或存在错误时返回非零。

服务器布局不同时把 JSON 清单放在仓库外，例如 `/srv/oip/private/import.json`。文件、资料和可选参数路径都相对 `--source`，只处理列出的文件。拒绝绝对路径、上级路径、越界链接和重复 id 或代码文件。

```json
[{"id":"stable-key","file":"team/a/main.py","profile":"notes/a.json","version":"meta/a.json","params":"inputs/a.json"}]
```

仅 `id`、`file` 必填。稳定 id 用来生成项目编号。切换旧布局时用原文件相对于源目录父级的路径作为 id，分隔符用 `/`。同一项目相同输入重复导入复用版本，代码和参数等输入变化创建新版本。确定名称可写入版本文件的 name。确认资料公开范围、样本外起点和代码可见性后再导入。以下 Linux 挂载示例未在目标主机执行，使用默认布局时去掉 `--manifest`。

```bash
official() { dc run --rm --no-deps -T -v /srv/oip/private:/import:ro -e OIP_OFFICIAL_DIR=/import/source api python scripts/seed_official.py --source /import/source --manifest /import/import.json "$@"; }
official --check
official
dc exec -T daily python -m oip.daily run
```

## 盘后与隔离

daily 默认 watch，行情完整交付后自动处理，生产留空 OIP_ASOF。若改用主机定时任务，停用 watch，按服务器时区执行 `dc run --rm --no-deps daily python -m oip.daily run`，确保 queue 和 worker 在线。

queue、daily、evolve 通过 inbox 交给单槽 worker。worker 以 UID 10001 运行，禁网、只读根目录，只读挂载行情与 inbox，可写缓存、独立日志和 outbox。它不挂载密钥、数据库、策略总目录或 Docker 套接字。不要扩容共用同一交接卷的 worker。API 和 evolve 需要访问获准使用的模型服务。mail 连接 private 和 front，只读挂载自带库 CA 并写独立日志文件。daily 不直接发信。生产出口按主机防火墙策略限制。
