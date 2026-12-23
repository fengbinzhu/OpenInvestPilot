# 日常运维与恢复

以下命令沿用[部署指南](deploy.md)的 dc 函数和目录。每次操作先确认项目名、数据卷和目标库。外部策略、日志、备份和验证报告仅保存在授权环境。

## 盘后、健康与日志

- 检查 `dc ps -a`、/api/health 与 /api/daily。health 的 503 表示数据库或行情就绪条件不满足。asof 是最后有效日，pending 为首个待补日，空库首次盘后前可为空。服务健康不保证日期已推进。
- 先核实行情交付、基准交易日、成分股名单和价格字段。补齐缺口后执行 `dc exec -T daily python -m oip.daily run`。指定日期用 `--date YYYY-MM-DD`。历史回放用 `python -m oip.daily replay --from YYYY-MM-DD --to YYYY-MM-DD`，在新的独立环境启动，不回拨已发布的有效日。重复运行同一天不重复入账。
- `dc logs --tail 100 api daily evolve queue worker` 查看近期事件。应用日志按时间、级别、模块、任务编号输出，目录 OIP_LOG_DIR，默认每文件 10 MiB，保留五份轮转。可用 `dc exec -T worker tail -n 80 /logs/worker.log` 查询计算错误。原始异常可能含敏感内容，只给授权维护人员查看。数据库 daily_logs 按日记录步骤、耗时和失败状态。
- queue 停止时等待任务保留。重启后运行中任务超过截止时间会失败，可重新提交。若任务堆积，查看 worker 心跳、卷权限、磁盘和超时。单槽交接期间不要手工删除锁或请求文件。MySQL 断开后先检查数据库健康，恢复后用一次测试回测验证。nginx 502 时检查 API 健康，重新创建 API 后重启 nginx 刷新内部地址。
- 命令行更新官方策略使用部署指南的只读 /import 命令。输入变化产生新版本，模拟账户继续绑定原版本。管理员从工作室进入官方详情，修改资料、隐藏标志、代码公开状态、样本外起点和标准区间，随后重算盘后结果。核准前样本外起点保持空白。

## 迁移到空 MySQL

1. 停止源端所有写入，确认无运行任务，先备份。将源 SQLite 库及**完整**策略目录放到受限目录 /srv/oip/import，分别为 app.db 和 strategies。源库先用对应代码升级到 Alembic head。若有 WAL，关闭所有连接后通过 SQLite 在线备份接口创建一致副本，不能单独复制活动数据库主文件。
2. 目标使用全新项目与空卷，先建表，禁止 seed。目标时间保留微秒，结果指标保留 JSON 的双精度表示，逻辑导入按外键顺序进行，版本来源和回复父键二次回填，显式插入自增主键。
3. 在仓库目录执行以下操作。数据库地址通过环境变量注入，不在命令中填写密码。

```bash
dc up -d --wait mysql
dc run --rm --no-deps api python -m alembic -c backend/alembic.ini upgrade head
transfer() { dc run --rm --no-deps -T -v /srv/oip/import:/source:ro -e OIP_SOURCE_URL=sqlite+aiosqlite:////source/app.db -e OIP_SOURCE_STRATEGY_DIR=/source/strategies api python "scripts/$1.py"; }
transfer migrate_sqlite_to_mysql
transfer verify_migration
```

核对程序检查 Alembic 版本、全部业务表的行数和按主键排序的 SHA-256、策略及结果文件摘要，并按个人曲线末点和账户有效日精确比较数据库净值。失败即停止切换，保留源端。失败的文件复制可能留下不完整目标，重试时使用新空卷。核对成功后再启动全部服务。

## 论坛附件

论坛上传的图片、视频和音频保存在策略目录的 media 子目录，随策略目录一起备份和迁移。总容量由 `OIP_MEDIA_TOTAL_MB` 设置，默认 5120。达到上限后不能继续上传，已有附件仍可查看。上传后 24 小时内没有发布的文件会在之后有人上传时清理。nginx 将附件请求体限制为 20 MB，每个连接的下载速度限制为每秒 1 MB。

## 备份与恢复

先安排维护窗口。停止 API、调度和 watch，确保没有运行中的写入。保留数据库服务。备份包含各表的 JSONL、策略与 runs 文件、UTC 时间戳和校验清单，不含行情、密钥、缓存或运行锁。归档内含账号密码哈希及私有策略，未内置加密，需加密存放并限制访问。只恢复可信备份。为临时文件和归档预留足够磁盘。

```bash
dc stop nginx api daily evolve queue worker
dc run --rm --no-deps -v /srv/oip/backup:/backup api python scripts/backup.py /backup
dc up -d --wait
```

恢复时将文件名替换为备份输出，在同一版本的新项目和新卷执行。不要对现有业务库执行。

```bash
fresh() { docker compose -p oip-restore --env-file /srv/oip/service.env -f deploy/docker-compose.yml "$@"; }
fresh up -d --wait mysql
fresh run --rm --no-deps api python -m alembic -c backend/alembic.ini upgrade head
fresh run --rm --no-deps -v /srv/oip/backup:/backup:ro api python scripts/restore.py /backup/oip-UTC.zip
fresh run --rm --no-deps -v /srv/oip/import:/source:ro -e OIP_SOURCE_URL=sqlite+aiosqlite:////source/app.db -e OIP_SOURCE_STRATEGY_DIR=/source/strategies api python scripts/verify_migration.py
```

最后的验证以同一时间点的 SQLite 副本为例。也可指定可连通的只读 MySQL 源和对应策略目录。单独恢复时 restore 自身也会核对清单、文件和净值。确认后再切换流量，暂留原卷供回滚。SQLite 本地使用同样的 backup.py、restore.py 和 verify_migration.py，通过 DATABASE_URL、OIP_STRATEGY_DIR 切换目标。先停止服务，恢复前在新库执行 Alembic upgrade head。

## 密钥轮换

通知用户重新登录，停止 API，使用密码管理器或 openssl rand -hex 32 生成新 OIP_SECRET_KEY，原子替换受限 env 文件并重新创建所有 API 实例，随后重启 nginx。验证旧 Cookie 返回 401，新登录可用。旧签名无法再校验，不要回滚到旧密钥。单独轮换数据库密码必须先在 MySQL 内更新对应账号，不能只改 env。证书轮换后检查 nginx 配置并重新加载。
