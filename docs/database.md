# 数据库表结构

本文供组内评审使用，说明有哪些表、表之间的关系、敏感数据怎样保存，以及上线前需要处理的安全问题。

- 当前唯一 head 为 `e8a75b9d3ca1`，共 37 张业务表，另有 Alembic 自用的 `alembic_version`。
- 目标 RDS 使用 MySQL 8.0.36（InnoDB），本地开发使用 SQLite，两者共用同一套定义。
- 表定义在 [`backend/oip/db.py`](../backend/oip/db.py)，结构变更通过 [`backend/migrations`](../backend/migrations/versions) 执行。

## 公开 UID 与内部主键

从 `9a41d13ffba0` 升级到 `e8a75b9d3ca1` 时，先停止写入并保留完整备份。迁移按批次给已有注册账号（含管理员）分配八位公开 UID，访客保持空值。`users.id` 和原有外键均保持不变。迁移的降级操作会移除 UID，再次升级会重新分配。需要保留已经对外使用的号码时，应恢复含 UID 的同版备份。

邮箱注册、第三方新建和 `python -m oip.admin --create` 使用同一分配逻辑。程序用安全随机数从 10000000 至 99999999 中抽取，通过唯一索引处理并发。遇到 UID 冲突时只回滚这次插入的保存点，在原事务中重新抽取。邮箱、登录名等其他冲突仍按各自规则处理。

`issued_uids.public_id` 指向 `users.public_id`。插入注册账号时同一事务写入一条引用，InnoDB 通过 `ON UPDATE RESTRICT` 禁止修改，删除用户时级联清除。SQLite 还使用本地触发器，即使连接关闭外键检查也不能改写号码。MySQL 不需要增加触发器权限。迁移后可用以下只返回计数的查询核对，两项都应为 0。

```sql
SELECT COUNT(*) AS missing_uid
FROM users u LEFT JOIN issued_uids i ON i.public_id = u.public_id
WHERE (u.id NOT LIKE 'guest-%' AND i.public_id IS NULL)
   OR (u.id LIKE 'guest-%' AND u.public_id IS NOT NULL);

SELECT COUNT(*) AS orphan_uid
FROM issued_uids i LEFT JOIN users u ON u.public_id = i.public_id
WHERE u.id IS NULL;
```

UID 在 API 中是八位十进制字符串。账户设置和论坛个人资料可复制 UID。帖子、回复列表只含显示名和管理员标识，不附完整 UID。点作者时服务端按当前可见的帖子获取资料。反馈列表仅对管理员附加 UID。管理员已通过身份验证后才能按 UID 调整额度。UID 不能用于登录、找回密码、退订或判定资源权限，网站不提供按 UID 反查邮箱的接口。

## aqtrader 迁移

先停止写入并备份数据库、策略及运行目录。不要用旧程序打开已导入新目录的库。旧版本的权限模型无法识别锁定标志。

1. `042aa81b65c9 → 386c926db320` 为版本增加引擎、市场、动态池、基准和源码锁。原有记录由服务端默认值标记为 `akquant`，保留历史结果，禁止再运行。新版本由应用显式写入 `aqtrader`。执行 `scripts/seed_official.py` 后，旧官方项目撤下，旧引擎模拟账户冻结。
2. `386c926db320 → 43b1f209ce62` 允许生成任务没有源版本。约束 `version_required_for_execution` 仍要求回测和自我进化任务关联版本。生成使用独立的公开模板。回退时只接受仍然存在的输出版本，遇到无输出或已清理的生成任务会停止，需先单独归档。降级到旧版本会丢失新的权限和执行元数据，恢复服务应使用升级前的成套备份。
3. 以同一套临时库分别在 SQLite 和 MySQL 8.0.36 核对。仅对隔离库执行下述往返命令。

```bash
python -m alembic -c backend/alembic.ini heads
python -m alembic -c backend/alembic.ini upgrade head
python -m alembic -c backend/alembic.ini check
python -m alembic -c backend/alembic.ini downgrade 042aa81b65c9
python -m alembic -c backend/alembic.ini upgrade head
python -m alembic -c backend/alembic.ini check
```

共享结算 `Close` 以标准资金存储。相同版本、起点、终点与行情快照的模拟账户可引用同一个结算，按各自 `initial_cash` 换算。冻结、赎回与收据仍归各账户所有。账户读取和通知规则见[记账方法](accounting.md)。

仅在 `OIP_GUEST_ENABLED=1` 时允许创建和使用独立的访客试用会话。关闭开关后已有访客会话也无法访问受限接口。有效期 30 天，登出即失效，过期账户在下一次结算计划中冻结。不会自动合并到注册账户。保留期限及过期数据清理策略须在正式开放前确认。

## 评审要点

1. **密码不保存明文。** 只保存 Argon2id 哈希，每个密码使用独立的随机盐，无法还原。
2. **登录令牌不保存原文。** 数据库里只有带密钥的摘要，拿到数据库也不能冒用已登录的会话。
3. **邮箱以明文保存，只在用户验证后写入账号。** 用于登录、找回密码和发送通知，不公开显示。不收集手机号、身份证号、银行卡或真实资金账户。
4. **上线前仍有几项要处理**，主要是服务器上的数据库访问限制、开通人机验证和确定数据保留期限，见[待处理的安全问题](#待处理的安全问题)。

## 哪些数据不在数据库里

| 内容 | 位置 | 数据库中保存什么 |
|---|---|---|
| 行情 | 只读行情目录 | 不保存，任务只记录行情摘要 |
| 策略代码 | 策略目录，每个版本一个文件夹 | 相对路径 `code_ref` 和内容摘要 `digest` |
| 净值曲线、成交、每日持仓 | 策略版本下的 `runs` 目录 | 相对路径和汇总指标 |
| 论坛图片，以及旧帖子的视频和音频 | 策略目录的 `media` 子目录 | 格式、大小和显示信息 |
| 与 AI 的对话 | 不保存 | 只记录调用状态和 token 用量 |
| 平台主密钥、数据库密码和发信密码 | 服务器环境变量 | 不保存。用户自带模型密钥的密文保存在 `model_connections` |

数据库和策略目录必须同时备份，只恢复其中一个会出现找不到文件的情况。

## 关系图

### 总图

包含全部 37 张表和 244 个字段。点击图片可以放大。从仓库根目录运行 `python scripts/build_schema_diagram.py` 可根据模型和迁移版本重新生成，只需要项目依赖、Playwright 和本地 Chromium。

[![数据库总图](assets/database-schema.png)](assets/database-schema.png)

下面按功能分成五张图，只列主键、外键和关键字段，完整字段见[字段说明](#字段说明)。`users`、`strategies` 和 `strategy_versions` 会重复出现。

### 账号与登录

```mermaid
erDiagram
    users ||--o| issued_uids : "锁定公开 UID"
    users ||--o{ sessions : "登录会话"
    users ||--o{ identities : "第三方登录"
    users |o--o{ mail_codes : "邮箱验证码"
    users ||--o{ rebalance_mail : "换仓邮件"
    users ||--o{ ai_calls : "AI 用量"
    users ||--o{ feedback : "反馈"
    users {
        string id PK
        int public_id UK "八位 UID，访客为空"
        string username UK
        string email UK "验证后写入，可空"
        string password_hash "Argon2id"
        string nickname
        bool is_admin
    }
    issued_uids {
        int public_id PK, FK "指向 users.public_id"
    }
    sessions {
        bool admin_at_login
        string token_hash PK "令牌摘要"
        string user_id FK
        datetime expires
    }
    identities {
        string provider PK
        string subject PK "对方平台的账号编号"
        string user_id FK
    }
    mail_codes {
        string id PK
        string user_id FK "可空"
        string email
        string purpose "用途"
        string digest "验证码摘要"
        datetime expires
    }
    rebalance_mail {
        string id PK
        string owner FK
        date day "每人每天一封"
        string status
    }
    ai_calls {
        int id PK
        string owner FK
        string status
    }
    feedback {
        string id PK
        string owner FK
        text text
    }
```

`auth_attempts`、`mail_quota` 和 `turnstile_tokens` 用于限速、发信额度和人机验证，与其他表没有关联。

### 模型与额度

```mermaid
erDiagram
    users ||--o| model_accounts : "模型偏好与余额"
    users ||--o{ model_connections : "个人连接"
    users ||--o| model_authorizations : "短期授权"
    users ||--o{ ai_platform_uses : "预留与结算"
    users ||--o{ ai_credit_entries : "额度流水"
    model_accounts {
        string owner PK, FK
        string connection_id
        string model
        bigint tokens
    }
    model_connections {
        string id PK
        string owner FK
        string provider
        text sealed
    }
    ai_platform_uses {
        string id PK
        string owner FK
        bigint reserved
        bigint charged
        string status
    }
    ai_credit_entries {
        int id PK
        string owner FK
        string use_id
        bigint delta
    }
```

### 策略与回测

```mermaid
erDiagram
    users ||--o{ backtest_uses : "回测限量"
    users |o--o{ strategies : "拥有"
    strategies ||--|{ strategy_versions : "版本"
    strategy_versions |o--o{ strategy_versions : "复制来源"
    users ||--o{ jobs : "提交"
    strategy_versions |o--o{ jobs : "运行或生成"
    jobs ||--o| backtest_results : "结果"
    users ||--o{ follows : "关注"
    strategies ||--o{ follows : "被关注"
    users ||--o{ alerts : "通知"
    strategies ||--o{ alerts : "相关策略"
    strategies {
        string id PK
        string owner FK "官方策略为空"
        string name
        bool official
        bool community
        datetime deleted
    }
    strategy_versions {
        string id PK
        string strategy_id FK
        string source_id FK
        int revision
        string engine
        string market
        string universe
        string benchmark
        bool locked
        string code_ref "代码路径"
        string digest
    }
    jobs {
        string id PK
        string owner FK
        string version_id FK
        string kind
        string status
        int slot "并发控制"
    }
    backtest_results {
        string job_id PK, FK
        json metrics
        json files "文件路径"
    }
    follows {
        string user_id PK, FK
        string strategy_id PK, FK
    }
    alerts {
        int id PK
        string owner FK
        string strategy_id FK
        string key "防止重复"
    }
```

### 每日结果与模拟投资

```mermaid
erDiagram
    strategy_versions ||--o{ portfolio_closes : "每日结算"
    strategy_versions ||--o| shared_results : "公开结果"
    portfolio_closes ||--o{ shared_results : "指向"
    users ||--o| wallets : "模拟账户"
    users ||--o{ paper_accounts : "模拟投资"
    strategy_versions ||--o{ paper_accounts : "使用版本"
    portfolio_closes |o--o{ paper_accounts : "最近结算"
    users ||--o{ sold_investments : "已卖出归档"
    portfolio_closes {
        string id PK
        string version_id FK
        date day
        string series_ref "曲线路径"
        json metrics
        json signal
    }
    shared_results {
        string version_id PK, FK
        string close_id FK
    }
    wallets {
        string owner PK, FK
        bigint initial "美分"
        bigint cash "美分"
        decimal rate "1 美元合人民币"
    }
    paper_accounts {
        string id PK
        string owner FK
        string version_id FK
        string close_id FK
        bigint amount "投入，美分"
        bigint proceeds "到账，美分"
    }
    sold_investments {
        string id PK
        string owner FK
        string name
        bigint amount
        bigint proceeds
    }
```

`daily_state`、`daily_logs` 和 `pending_removals` 供系统内部使用，没有外键。

### 论坛与评论

```mermaid
erDiagram
    users ||--o{ posts : "发帖"
    posts |o--o{ posts : "回复"
    posts ||--o{ post_likes : "点赞"
    users ||--o{ post_likes : "点赞人"
    posts ||--o{ post_mentions : "提及"
    strategies ||--o{ post_mentions : "被提及"
    posts |o--o{ media : "附件"
    users ||--o{ media : "上传"
    users ||--o{ comments : "评论"
    strategy_versions ||--o{ comments : "版本评论"
    comments |o--o{ comments : "回复"
    posts {
        string id PK
        string owner FK
        string parent_id FK
        text text "删除后为空"
        datetime created
    }
    post_likes {
        string post_id PK, FK
        string user_id PK, FK
    }
    post_mentions {
        string post_id PK, FK
        string strategy_id PK, FK
        string label
    }
    media {
        string id PK
        string owner FK
        string post_id FK
        string mime
        int size
    }
    comments {
        string id PK
        string owner FK
        string version_id FK
        string parent_id FK
        text text
    }
```

## 通用约定

- **编号**：主要业务表使用随机的 32 位十六进制编号，不能按顺序猜到。日志、通知等表使用自增整数。
- **时间**：统一保存 UTC 时间，不带时区标记。
- **金额**：模拟账户以整数美分保存，避免小数误差。
- **外键**：没有设置级联删除，删除顺序由程序控制，见[数据删除](#数据删除)。
- **访问**：程序通过 SQLAlchemy 访问数据库，用户输入作为参数传入，不拼接进 SQL。

## 字段说明

「空」一列标“是”表示可以为空。

### 账号与登录

**`users`　用户**

| 字段 | 类型 | 空 | 说明 |
|---|---|---|---|
| `id` | varchar(64) | | 主键 |
| `public_id` | int | 是 | 公开 UID，唯一、不可修改，仅访客为空 |
| `username` | varchar(64) | | 内部登录标识，唯一。新账号自动生成，已有登录名仍有效，不在论坛展示 |
| `password_hash` | varchar(255) | | Argon2id 哈希。只用第三方登录的账号为空字符串，不能用密码登录 |
| `nickname` | varchar(64) | 是 | 显示昵称。为空时用“用户”或“User ”加 UID 后四位。普通用户不能用保留名称 |
| `is_admin` | bool | | 管理员标记，只能在服务器上用命令修改 |
| `alerts` | bool | | 是否接收站内换仓提醒 |
| `email` | varchar(254) | 是 | 已验证的邮箱，唯一，保存为小写，不公开。没有绑定时为空 |
| `email_verified` | datetime | 是 | 邮箱通过验证的时间 |
| `mail_language` | varchar(2) | 是 | 换仓邮件的语言，`zh` 或 `en` |
| `mail_subscription` | varchar(64) | 是 | 换仓邮件的订阅编号，为空表示关闭。重新开启或更换邮箱后会更新，旧退订链接随之失效 |

**`issued_uids`　已分配的 UID**

| 字段 | 类型 | 空 | 说明 |
|---|---|---|---|
| `public_id` | int | | 非自增主键，外键指向 `users.public_id`。与账号同时写入和备份 |

**`sessions`　登录会话**

| 字段 | 类型 | 空 | 说明 |
|---|---|---|---|
| `token_hash` | varchar(64) | | 主键，登录令牌的 HMAC-SHA256 摘要 |
| `user_id` | varchar(64) | | 用户，外键 |
| `admin_at_login` | bool | | 登录时的角色。与当前角色不同则拒绝该会话 |
| `expires` | datetime | | 普通登录 30 天，活跃时最多每小时续期一次。管理员固定 24 小时，访客固定 30 天 |

**`identities`　第三方登录绑定**

| 字段 | 类型 | 空 | 说明 |
|---|---|---|---|
| `provider` | varchar(64) | | 联合主键，`google`、`microsoft`、`github` 或 `apple` |
| `subject` | varchar(255) | | 联合主键，用户在对方平台的账号编号 |
| `user_id` | varchar(64) | | 用户，外键。同一用户在每个平台最多绑定一个账号 |
| `created` | datetime | | 绑定时间 |

Google 登录按 `sub` 识别。首次登录仅对 Google 已验证且有权威性的邮箱自动匹配网站已验证邮箱，规则见[登录方式](sign-in.md)。符合条件的邮箱写入 `users.email`。Microsoft、GitHub 和 Apple 不按邮箱合并。不保存第三方登录的头像和访问令牌。

**`mail_codes`　邮箱验证码**

| 字段 | 类型 | 空 | 说明 |
|---|---|---|---|
| `id` | varchar(64) | | 主键，随机的请求编号，提交验证码时必须带上 |
| `purpose` | varchar(64) | | `register` 注册、`reset` 重置密码、`bind` 绑定邮箱 |
| `email` | varchar(254) | | 申请验证的邮箱 |
| `user_id` | varchar(64) | 是 | 外键，申请人或该邮箱所属的账号。新邮箱注册时为空 |
| `digest` | varchar(64) | | 验证码的 HMAC-SHA256 摘要，不保存原文。没有发出验证码时为空字符串 |
| `source` | varchar(64) | | 来源地址的 HMAC-SHA256 摘要，不保存 IP 原文 |
| `errors` | int | | 输错次数，满 5 次失效 |
| `expires` | datetime | | 过期时间，发送后 10 分钟。使用后立即过期 |
| `created` | datetime | | 申请时间，用于限制发送次数。满 1 小时后清理 |

**`rebalance_mail`　换仓邮件队列**

| 字段 | 类型 | 空 | 说明 |
|---|---|---|---|
| `id` | varchar(64) | | 主键 |
| `owner` | varchar(64) | | 收件人，外键。`owner` 和 `day` 联合唯一，保证每人每天最多一封 |
| `day` | date | | 换仓信号所属的交易日 |
| `items` | json | | 策略编号、名称、买入和卖出数量，不含金额和收益 |
| `attempts` | int | | 已尝试发送的次数，最多 5 次 |
| `due` | datetime | 是 | 下次发送时间，处理完毕后为空 |
| `lease` | varchar(64) | 是 | 正在发送的标记，防止多个进程重复发送 |
| `status` | varchar(64) | | `pending`、`retry`、`sent`、`skipped` 或 `failed` |

队列不保存邮箱，发送时读取用户当前的邮箱和订阅状态。

**`mail_quota`　每日发信额度**

全站共用一行。`id` 为主键，`day` 为 UTC 日期，`used` 统计当日全部邮件，`rebalance_used` 单独统计换仓邮件。换仓邮件上限为总额的 70% 向下取整，达到上限后顺延。验证码和安全通知可以使用余量。

**`turnstile_tokens`　已使用的人机验证令牌**：`digest` 为主键，保存令牌摘要，防止重复使用。`expires` 为过期时间，约 6 分钟后清理。

**`auth_attempts`　登录限速**

| 字段 | 类型 | 空 | 说明 |
|---|---|---|---|
| `id` | int | | 主键，自增 |
| `key` | varchar(64) | | 接口和来源地址的 HMAC-SHA256 摘要，不保存 IP 原文 |
| `created` | datetime | | 尝试时间。超过 60 秒的记录会在之后的登录请求中清理 |

**`ai_calls`　AI 用量**

| 字段 | 类型 | 空 | 说明 |
|---|---|---|---|
| `id` | int | | 主键，自增 |
| `owner` | varchar(64) | | 用户，外键 |
| `status` | varchar(64) | | 调用状态 |
| `input_tokens`、`output_tokens` | int | 是 | token 用量 |
| `created` | datetime | | 调用时间，用于计算每日限额 |

**`feedback`　用户反馈**

| 字段 | 类型 | 空 | 说明 |
|---|---|---|---|
| `id` | varchar(64) | | 主键 |
| `owner` | varchar(64) | | 用户，外键 |
| `kind` | varchar(64) | | 反馈类型 |
| `text` | text | | 反馈内容，仅本人和管理员可见。管理员看到的 UID 通过 `owner` 关联获取，不接受客户端代填 |
| `created` | datetime | | 提交时间 |

### 模型与额度

| 表 | 用途与字段 |
|---|---|
| `model_accounts` | 按 `owner` 记录 `provider`、`connection_id`、`model`、`consented` 与 `tokens`。空余额表示尚未发放，0 表示用尽 |
| `model_connections` | `id` 为主键，`owner` 和 `provider` 联合唯一。`endpoint` 为服务地址，`sealed` 为认证加密密文，`suffix` 只含末四位，另存 `models`、`verified`、`usable`、`created` |
| `model_authorizations` | `owner` 为主键，保存短期授权的状态、浏览器和会话摘要、PKCE 校验材料、待替换的连接编号及过期时间 |
| `ai_platform_days` | `day` 为主键，`used` 为当日已占用的平台请求数 |
| `ai_platform_uses` | `id` 标记一笔调用。记录 `owner`、`model`、`purpose`、`reserved`、`charged`、`input_tokens`、`output_tokens`、`estimated`、`status` 和 `created`。超时回收只结算一次 |
| `ai_credit_entries` | `id` 为主键。记录 `owner`、操作者 `actor`、调用 `use_id`、原因 `reason`、变动 `delta`、余额 `balance` 和发生时间 `created`。单位为 token |

个人模型主密钥和数据库备份要分开保存。数据库恢复后没有对应主密钥，需要用户重新填写密钥。

### 策略与回测

**`strategies`　策略**

| 字段 | 类型 | 空 | 说明 |
|---|---|---|---|
| `id` | varchar(64) | | 主键 |
| `owner` | varchar(64) | 是 | 用户，外键。官方策略为空 |
| `name` | varchar(128) | | 策略名称 |
| `official` | bool | | 官方策略 |
| `community` | bool | | 用户发布到社区的策略 |
| `code_public` | bool | | 是否公开源代码 |
| `hidden` | bool | | 不在列表中显示，用于内置模板 |
| `withdrawn` | bool | | 已撤回发布 |
| `deleted` | datetime | 是 | 移入“最近删除”的时间，可以恢复。仅用于私有策略 |

`official` 和 `community` 都为否时，策略是私有的，只有本人能访问。

**`strategy_versions`　策略版本**

| 字段 | 类型 | 空 | 说明 |
|---|---|---|---|
| `id` | varchar(64) | | 主键 |
| `strategy_id` | varchar(64) | | 所属策略，外键 |
| `source_id` | varchar(64) | 是 | 复制来源的版本，外键，指向本表 |
| `revision` | int | | 版本号 |
| `kind` | varchar(64) | 是 | 引擎代码类型 |
| `signal_type` | varchar(16) | 是 | 按可投资范围区分时序、截面。不能判断时为空 |
| `library_path` | varchar(1024) | 是 | 官方策略的来源目录，仅管理员可见 |
| `source_released` | bool | | 此版本的源码是否已公开 |
| `engine` | varchar(64) | | 新版本 aqtrader，迁移前版本 akquant |
| `market` | varchar(64) | 是 | AShare 或 AShareETF，旧版本可空 |
| `universe` | varchar(64) | 是 | 动态池名，使用固定标的时为空 |
| `benchmark` | varchar(64) | 是 | 该版本由引擎解析的基准 |
| `locked` | bool | | 官方来源及其派生版本的锁定标志。按数据库当前管理员身份判断，不允许公开代码或交给模型 |
| `code_ref` | varchar(200) | | 代码所在文件夹的相对路径 |
| `digest` | varchar(64) | | 代码内容摘要 |
| `pool` | json | | 股票池 |
| `params`、`limits` | json | | 策略参数，以及参数允许的范围 |
| `restricted` | bool | | 受限来源，禁止公开。锁定版本另按管理员身份检查 |
| `placeholder` | bool | | 由内置模板生成 |
| `note` | text | 是 | 版本备注 |
| `standard_start`、`standard_end` | date | 是 | 标准回测区间 |
| `source_released` | boolean | 否 | 管理员确认后永久公开该官方版本的入口文件，默认关闭 |
| `oos_start` | date | 是 | 样本外开始日期 |
| `profile_draft` | bool | | 策略介绍是否为草稿 |
| `tags`、`summary`、`how_it_works`、`highlights` | json / text | 是 | 策略介绍 |
| `rebalance_frequency`、`rebalance_threshold` | varchar(64) / double | 是 | 调仓频率和阈值 |
| `edit_regions` | json | 是 | 已停用，保留以兼容旧数据 |

**`backtest_uses`　回测限量记录**

`id` 为主键。`owner`、`created` 用来计算每位用户过去 24 小时的提交量，`pending` 标记等待执行的预留。清理任务历史不重置提交量。

**`jobs`　后台任务**

| 字段 | 类型 | 空 | 说明 |
|---|---|---|---|
| `id` | varchar(64) | | 主键，以时间开头，可按提交顺序排序 |
| `owner` | varchar(64) | | 用户，外键 |
| `version_id` | varchar(64) | 是 | 运行的策略版本，外键。仅生成任务可空 |
| `kind` | varchar(64) | | `backtest` 回测、`generate` 生成策略、`evolve` 自进化 |
| `status` | varchar(64) | | `queued`、`running`、`succeeded`、`failed` 或 `cancelled` |
| `slot` | int | 是 | 仅运行中有值。`owner` 和 `slot` 联合唯一，由数据库保证每人同时最多一个回测或生成、一个自进化 |
| `inputs` | json | | 用户提交的参数，包括生成要求和进化目标的文字 |
| `snapshot` | json | 是 | 运行时的费用、基准、行情摘要和进度 |
| `favorite`、`memo` | bool / varchar(200) | 备注可空 | 收藏和备注，仅本人可见 |
| `error` | varchar(512) | 是 | 失败原因 |
| `created`、`started`、`finished`、`deadline` | datetime | 除 `created` 外可空 | 提交、开始、结束和超时时间 |

**`backtest_results`　回测结果**

| 字段 | 类型 | 空 | 说明 |
|---|---|---|---|
| `job_id` | varchar(64) | | 主键，同时是任务外键 |
| `metrics` | longtext（JSON） | | 汇总指标 |
| `files` | json | | 曲线、成交、持仓等文件的相对路径 |

**`follows`　关注**：`user_id` 和 `strategy_id` 组成联合主键，都是外键。

**`alerts`　站内通知**

| 字段 | 类型 | 空 | 说明 |
|---|---|---|---|
| `id` | int | | 主键，自增 |
| `owner` | varchar(64) | | 接收人，外键 |
| `key` | varchar(128) | | 与 `owner` 联合唯一，防止重复通知 |
| `kind` | varchar(64) | | 通知类型 |
| `strategy_id` | varchar(64) | | 相关策略，外键 |
| `data` | json | | 通知内容，例如买卖的股票 |
| `seen` | bool | | 是否已读 |
| `created` | datetime | | 通知时间 |

### 每日结果与模拟投资

**`portfolio_closes`　每日结算**

| 字段 | 类型 | 空 | 说明 |
|---|---|---|---|
| `id` | varchar(64) | | 主键，由曲线路径、日期和样本外日期计算得到 |
| `version_id` | varchar(64) | | 策略版本，外键 |
| `day` | date | | 结算日期 |
| `series_ref` | varchar(300) | | 曲线文件的相对路径 |
| `cash` | double | | 当日现金，人民币 |
| `metrics` | longtext（JSON） | | 截至当日的指标 |
| `snapshot` | json | | 费用、基准和行情摘要 |
| `signal` | longtext（JSON） | | 下一交易日的调仓信号 |

**`shared_results`　公开结果**：`version_id` 为主键和外键，`close_id` 指向当前公开展示的结算。

**`wallets`　模拟账户**

| 字段 | 类型 | 空 | 说明 |
|---|---|---|---|
| `owner` | varchar(64) | | 主键，同时是用户外键，每人一个 |
| `initial` | bigint | | 初始资金，美分 |
| `cash` | bigint | | 可用现金，美分 |
| `rate` | decimal(12,6) | | 1 美元合多少人民币，开户时固定 |

**`paper_accounts`　模拟投资**

| 字段 | 类型 | 空 | 说明 |
|---|---|---|---|
| `id` | varchar(64) | | 主键 |
| `owner` | varchar(64) | | 用户，外键 |
| `version_id` | varchar(64) | | 投资的策略版本，外键 |
| `start`、`closed` | date | `closed` 可空 | 开始和卖出日期 |
| `initial_cash` | decimal(18,2) | | 投入金额，人民币 |
| `amount`、`proceeds` | bigint | 是 | 投入和卖出到账金额，美分 |
| `close_id` | varchar(64) | 是 | 最近一次结算，外键 |
| `pending_start` | bool | | 等待开始 |
| `frozen` | bool | | 停止每日更新 |
| `replay` | bool | | 使用历史行情回放 |
| `error` | varchar(512) | 是 | 更新失败的原因 |

**`sold_investments`　已卖出投资的归档**

策略被彻底删除后，用它保留账户历史。字段为 `id`、`owner`、`name`（策略名）、`start`、`closed`、`amount`、`proceeds` 和 `detail`（账户计算所需的行情结果）。只有 `owner` 是外键，不引用已删除的策略。

**内部使用的表**

| 表 | 字段 | 用途 |
|---|---|---|
| `daily_state` | `id`、`asof`、`pending` | 只有一行，记录已更新到哪天和待补的日期 |
| `daily_logs` | `id`、`day`、`step`、`status`、`seconds`、`error`、`created` | 盘后更新日志 |
| `pending_removals` | `path` | 等待清理的文件路径 |

### 论坛与评论

**`posts`　帖子和回复**

| 字段 | 类型 | 空 | 说明 |
|---|---|---|---|
| `id` | varchar(64) | | 主键 |
| `owner` | varchar(64) | | 作者，外键 |
| `parent_id` | varchar(64) | 是 | 回复的帖子，外键，指向本表。为空表示主帖 |
| `text` | text | 是 | 正文，删除后清空 |
| `created` | datetime | | 发布时间 |

**`media`　帖子附件**

| 字段 | 类型 | 空 | 说明 |
|---|---|---|---|
| `id` | varchar(64) | | 主键 |
| `owner` | varchar(64) | | 上传者，外键 |
| `post_id` | varchar(64) | 是 | 所属帖子，外键。上传后尚未发帖时为空 |
| `position` | int | | 显示顺序 |
| `mime`、`size` | varchar(64) / int | | 文件格式和字节数。现在只接受图片，旧的视频和音频仍可播放 |
| `meta` | json | | 宽高、时长、缩略图等显示信息 |
| `created` | datetime | | 上传时间 |

**`post_likes`　点赞**：`post_id` 和 `user_id` 组成联合主键，都是外键。

**`post_mentions`　帖子 @ 的策略**：`post_id` 和 `strategy_id` 组成联合主键，都是外键。`label` 保存发帖时的策略名。

**`comments`　策略版本评论（已停用）**：功能已由论坛帖子取代，旧数据暂时保留，没有读写接口。`id` 为主键，`owner`、`version_id`、`parent_id` 为外键，另有 `text` 和 `created`。

## 索引

除主键和唯一约束外，以下字段建有索引。MySQL 还会为没有索引的外键自动建立索引。

| 表 | 索引字段 |
|---|---|
| `users` | `mail_subscription`。退订链接使用独立订阅编号与签名 |
| `backtest_uses` | `owner` 与 `created` 的组合 |
| `ai_platform_uses` | `owner`，以及 `status` 与 `created` 的组合 |
| `ai_credit_entries` | `owner` |
| `jobs` | `status` |
| `posts` | `owner`、`parent_id`、`created` |
| `comments` | `owner`、`version_id` |
| `media` | `owner`、`post_id` |
| `post_mentions` | `strategy_id` |
| `auth_attempts` | `key`、`created` |
| `mail_codes` | `email`、`user_id`、`source`、`created` |
| `rebalance_mail` | `due` |
| `turnstile_tokens` | `expires` |
| `daily_logs` | `day` |
| `alerts`、`ai_calls`、`feedback`、`paper_accounts`、`sold_investments` | `owner` |

## 敏感数据的保护

| 数据 | 保护方式 |
|---|---|
| 密码 | Argon2id，内存 64 MiB、迭代 3 次、并行 4，16 字节随机盐。注册时限制 8 至 128 个字符。修改密码后注销该用户的全部会话 |
| 登录令牌 | 256 位随机数，原文只在用户浏览器的 Cookie 中。Cookie 禁止脚本读取，不随跨站请求发送，生产环境强制 HTTPS |
| 邮箱 | 验证后才写入账号，只有本人能在网站上看到。注册、找回和绑定时，不提示邮箱是否已注册 |
| 验证码 | 6 位随机数，只保存带密钥的摘要。10 分钟有效，只能用一次，最多错 5 次 |
| 网站密钥 | `OIP_SECRET_KEY` 至少 32 个字符，只从环境变量读取。更换后所有用户需要重新登录，旧验证码和退订链接失效 |
| 登录尝试 | 注册、登录、找回密码和第三方登录按来源地址分别限速，默认每分钟 30 次。可开启 Cloudflare 人机验证 |
| 验证码发送 | 同一邮箱每分钟 1 次、每小时 5 次，同一来源每小时 20 次，全站默认每天 400 次 |
| 私有策略、回测和账户 | 接口按登录用户过滤，不能通过修改编号读取他人的数据 |
| 策略计算 | 计算容器没有网络，也没有数据库密码，策略代码接触不到数据库 |
| 数据库端口 | Compose 中的 MySQL 只连接内部网络，不对外开放端口 |

以下内容以明文保存：邮箱、用户名、昵称、帖子、评论、反馈、回测备注、生成要求、进化目标和模拟投资记录。它们需要显示或参与计算，依靠访问权限保护。

## 数据删除

| 操作 | 数据库中的变化 |
|---|---|
| 退出登录 | 删除当前会话。过期会话在有人登录时清理 |
| 修改或重置密码 | 删除该用户的全部会话，并作废未使用的验证码 |
| 移除邮箱 | 清空邮箱、验证时间和换仓邮件设置，并作废未使用的验证码 |
| 删除帖子 | 清空正文并删除附件，保留空记录以维持回复关系 |
| 删除私有策略 | 写入 `deleted` 时间，可以恢复 |
| 彻底删除私有策略 | 删除版本、任务、结果、评论、关注、通知和提及，文件进入清理队列。已卖出的投资先归档 |
| 解绑第三方登录 | 删除对应的绑定记录。不能解绑最后一种登录方式 |

目前没有注销账号的功能，`ai_calls`、`alerts`、`daily_logs` 和 `rebalance_mail` 也没有保留期限。

## 待处理的安全问题

已经解决：

- **数据库账号分开**：网站账号只能读写数据，改表结构使用单独的升级账号。
- **备份加密**：备份默认用 age 加密，密钥与备份分开保存。
- **外接数据库加密连接**：默认验证证书和主机名，生产模式拒绝未验证的连接。
- **找回和修改密码**：绑定邮箱后可以自行操作，修改后所有设备都要重新登录。
- **登录名猜测**：登录名不存在时也执行一次哈希计算，不能再靠响应时间判断。

以下不足**尚未**解决：

| 优先级 | 问题 | 建议 |
|---|---|---|
| 上线前 | 如果组里提供的是独立数据库服务器，现有的内部网络隔离不再适用 | 由数据库管理员限制来源地址，并强制加密连接 |
| 上线前 | 邮件和人机验证已开发，但还没有正式的发信服务和 Cloudflare 账号 | 由组里提供后配置，并用真实邮箱测试 |
| 上线前 | 没有绑定邮箱的旧账号不能找回密码 | 开通邮件后提醒用户绑定 |
| 内测期间 | 登录只按来源地址限速，没有按账号限速 | 开启人机验证，并增加按账号限速 |
| 内测期间 | 没有注销账号的功能，日志类数据长期保留 | 确定保留期限，增加注销流程 |
| 可以延后 | MySQL 默认排序规则不区分大小写，而部分第三方账号编号区分大小写。编号足够长，实际冲突的可能性极低 | 将 `identities.subject` 改为区分大小写的排序规则 |

## 计划中的改动

- **删除 `comments` 表**：功能已停用，确认旧评论不再需要后再删表。
- **微信登录**：等企业认证和域名备案完成后开发，绑定关系可以沿用 `identities` 表。

## 需要评审确认

1. 数据库由组里提供还是使用 Compose 自带的 MySQL？如果由组里提供，能否按部署文档创建网站和升级两个账号？
2. 邮箱目前以明文保存，便于登录和发送通知。是否需要改为加密保存？加密后需要另外管理密钥。
3. 用户数据、日志、邮件记录和备份分别保留多久？
4. 用户注销后，已发布的策略和帖子是删除还是匿名保留？
