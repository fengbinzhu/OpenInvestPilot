# 登录、邮箱和人机验证

## 邮箱与密码

登录页统一显示“邮箱”。已有账号仍可用邮箱、原用户名或已绑定的第三方服务登录，管理员也可使用原用户名。所有环境在未配置邮件时都显示“注册暂未开放”。配置邮件后，用户验证邮箱并设置密码即可注册，昵称选填，不限制邮箱域名。系统生成随机的内部标识，昵称为空时显示“用户”和短码。

仅隔离的自动测试可同时设置 `OIP_ENV=test` 和 `OIP_TEST_USERNAME_REGISTRATION=1`，在无邮件时调用注册接口创建旧式测试账号。开关默认关闭，不显示用户名注册表单，也不放开第三方注册。开发或生产服务开启它会拒绝启动。启用邮件后仍须验证邮箱。

验证码为 6 位数字，有效期 10 分钟。同一用途只认最新一封，最多输错 5 次。请求编号、用途和邮箱要同时匹配。系统只保存验证码的 HMAC 摘要。每个邮箱 60 秒一次、每小时 5 次，每个来源每小时 20 次。发码响应不透露邮箱是否注册。已注册邮箱再次申请注册会收到账号提醒，未注册邮箱申请找回不会收到邮件。

绑定或更换需要验证新邮箱，有密码的用户更换或移除还要输入当前密码。邮箱是唯一登录方式时可以更换邮箱，也可以先绑定另一种登录方式。移除邮箱会关闭换仓邮件。设置或重置密码会注销全部设备并作废其他验证码。邮箱变更提醒发往原地址，密码变更提醒发往已验证的地址。

发信设置、域名验证和试发命令见[部署指南](deploy.md)。换仓邮件需要单独启动 `python -m oip.mail`，Compose 已包含该服务。

## 公开 UID

注册用户的账户页和论坛个人资料显示同一个八位 UID。复制按钮只复制八位数字，不能用 UID 登录或找回密码。没有昵称时显示“用户”或“User ”加后四位，重名时点作者查看完整 UID。

服务器管理员可用 `python -m oip.admin --uid <八位数字>` 或 `python -m oip.admin --email <已验证邮箱>` 为已有账号授权。追加 `--revoke` 可撤权。两个选项不能同时使用，也不能搭配 `--create`。实际权限变化会注销原有会话。

## 登录时长

普通账号的 Cookie 和服务端会话有效期为 30 天。通过认证的请求每小时最多自动续期一次，到期后需要重新登录。管理员固定 24 小时，访客固定 30 天。授予或撤销管理员权限、重设密码时会注销该账号所有设备。退出只注销当前设备。

## Cloudflare Turnstile

在 Turnstile 创建站点并登记允许的实际主机名。将 `OIP_PUBLIC_URL` 设为站点根地址。`OIP_TURNSTILE_SITE` 是公开站点密钥，`OIP_TURNSTILE_SECRET` 只交给 API，两项一起填写或一起留空。浏览器和 API 需允许通过 HTTPS 访问 `challenges.cloudflare.com`。

密码登录、注册和发码（包括登录后绑定）分别校验 `login`、`register` 和 `send_code`，核对主机名。令牌只能用一次。验证失败或服务不可达都要重新验证。临时关闭时同时清空两项，执行 `dc up -d --no-deps --force-recreate api`，保留登录限速。Nginx 会通过 Docker DNS 重新解析 API 地址。服务恢复后填回密钥并重新创建 API。

本机验收用 `scripts/account_preview.py` 的假组件、假校验服务和假 SMTP。生产环境拒绝[官方测试密钥](https://developers.cloudflare.com/turnstile/troubleshooting/testing/)。服务端按 [Siteverify 说明](https://developers.cloudflare.com/turnstile/get-started/server-side-validation/)校验，并在数据库中短期保留已用令牌摘要。

### 本机验收

在仓库根目录，用项目的 Python 运行下列命令。选择新的空目录和空闲端口，目录中只放合成数据和测试邮件。

```powershell
python scripts/account_preview.py --directory D:\oip-account-check --port 8816
```

打开 `http://127.0.0.1:8816/#A-Shares/trend`，用 `example.test` 地址注册。验证码在所选目录的 `mail/*.eml` 中。可加 `--no-mail` 或 `--no-turnstile` 分别关闭两项。按 Ctrl+C 结束。每次启动生成新密钥，旧会话、验证码和退订链接会失效。

## 第三方登录

Google、Microsoft、GitHub 和 Apple 按渠道配置，微信显示“即将开放”。第三方登录不经过 Turnstile。

在受限配置文件中设置 `OIP_PUBLIC_URL`，填写用户在浏览器里打开的网站地址，不带末尾斜杠，例如 `https://openinvestpilot.ai`。登录必须从这个地址发起，用其他地址打开时，页面会提示正确地址。除本机外必须使用 HTTPS。

在各平台登记的回调地址为：

```text
<OIP_PUBLIC_URL>/api/auth/google/callback
<OIP_PUBLIC_URL>/api/auth/microsoft/callback
<OIP_PUBLIC_URL>/api/auth/github/callback
<OIP_PUBLIC_URL>/api/auth/apple/callback
```

凭据只写入受限配置文件，不要提交到仓库。服务器需要能访问各平台的接口。

### 各平台凭据

| 渠道 | 申请位置 | 需要填写 |
| --- | --- | --- |
| Google | Google Cloud Console，创建 OAuth 客户端，类型选“Web 应用” | `OIP_GOOGLE_ID`、`OIP_GOOGLE_SECRET` |
| Microsoft | Microsoft Entra 管理中心，应用注册，平台选 Web，账号类型选“任何组织目录和个人 Microsoft 账号” | `OIP_MICROSOFT_ID`（应用程序 ID）、`OIP_MICROSOFT_SECRET`（客户端密码的“值”） |
| GitHub | Settings → Developer settings → OAuth Apps | `OIP_GITHUB_ID`、`OIP_GITHUB_SECRET` |
| Apple | Apple Developer，创建 Services ID 和 Sign in with Apple 密钥 | `OIP_APPLE_ID`（Services ID）、`OIP_APPLE_TEAM`、`OIP_APPLE_KEY_ID`、`OIP_APPLE_KEY`（.p8 文件内容，换行写成 `\n`） |

Google、Microsoft 和 GitHub 可以在本机测试，将 `OIP_PUBLIC_URL` 设为 `http://localhost:端口`，并用同一地址打开网站。Apple 需要付费开发者账号和 HTTPS 正式域名，不能在本机测试。

一个渠道的几项设置要么都填，要么都留空。只填一部分时，API 不会启动，并提示缺少的设置。

### 账号规则

- 开放注册后，首次使用第三方登录会自动创建账号，用户无需设置用户名。第三方服务的登录名不作为公开昵称。
- 已有账号可先用原方式登录，再点右上角头像，在“登录方式”中手动绑定。Google 的自动关联条件见下文。
- 一个第三方账号只能绑定一个用户。没有设置密码的账号，不能解绑最后一种登录方式。
- Microsoft、Apple 只请求 `openid`，GitHub 不申请邮箱权限。这三种登录只按渠道和账号编号认人，即使服务商返回邮箱也不据此合并。

### Google 邮箱与已有账号

Google 授权范围为 `openid email`，不请求 `profile`，也不读取 Gmail 邮件。服务器通过授权码在 Google 的令牌端点交换令牌，先检查签发方、受众、有效期和本次登录的 nonce。Google 登录只按 `sub` 识别。已绑定的编号直接进入原账号，Google 侧改地址不会改写已保存的本站邮箱。旧账号没有邮箱时，仅在地址可信且未被占用时补齐。

对尚未绑定的编号，读取 ID 令牌的 `email`、`email_verified` 和 `hd`。邮箱沿用本站的去首尾空白与小写规则，不取消点号或加号后缀。按[Google 身份校验说明](https://developers.google.com/identity/gsi/web/guides/verify-google-id-token)区分邮箱归属。本站要求 `email_verified` 严格为真，并且邮箱属于 `gmail.com`、`googlemail.com` 或带有非空的 Google 托管域名声明 `hd`。`googlemail.com` 按本站兼容规则处理。只保存账号编号和符合条件的已验证邮箱，不保留令牌或个人资料。

- 找到相同的已验证邮箱时，给原账号增加 Google 登录方式，保留原密码和数据。关闭注册也允许此操作。已有其他 Google 编号时拒绝替换。自动关联成功后，在发信可用且当日额度足够时发送安全通知，邮件失败不撤销登录。
- 地址不符合条件或本站邮箱尚未验证时，不自动关联。若同邮箱已存在，先通过原方式登录，再在账户中手动绑定。开放注册且未找到账号时，可以创建账号，可信地址直接保存为已验证邮箱，其他情况提示自行验证绑定。
- 先用 Google 登录后又尝试邮箱注册，页面仍返回统一提示。已有 Google 登录方式的用户会收到邮件，说明可继续使用 Google 登录，或通过找回密码设置密码。保存的邮箱也可用于账户通知。
