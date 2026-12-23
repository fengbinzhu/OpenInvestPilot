# 第三方登录

支持 Google、Microsoft、GitHub 和 Apple。每个渠道填好凭据并重启 API 后，登录按钮自动启用。没有填写的渠道显示“即将开放”。用户名和密码登录不受影响。

## 通用设置

在 `.env` 中设置 `OIP_PUBLIC_URL`，填写用户在浏览器里打开的网站地址，不带末尾斜杠，例如 `https://openinvestpilot.ai`。登录必须从这个地址发起，用其他地址打开时，页面会提示正确地址。除本机外必须使用 HTTPS。

在各平台登记的回调地址为：

```text
<OIP_PUBLIC_URL>/api/auth/google/callback
<OIP_PUBLIC_URL>/api/auth/microsoft/callback
<OIP_PUBLIC_URL>/api/auth/github/callback
<OIP_PUBLIC_URL>/api/auth/apple/callback
```

凭据只写入 `.env`，不要提交到仓库。服务器需要能访问各平台的接口。

## 各平台凭据

| 渠道 | 申请位置 | 需要填写 |
| --- | --- | --- |
| Google | Google Cloud Console，创建 OAuth 客户端，类型选“Web 应用” | `OIP_GOOGLE_ID`、`OIP_GOOGLE_SECRET` |
| Microsoft | Microsoft Entra 管理中心，应用注册，平台选 Web，账号类型选“任何组织目录和个人 Microsoft 账号” | `OIP_MICROSOFT_ID`（应用程序 ID）、`OIP_MICROSOFT_SECRET`（客户端密码的“值”） |
| GitHub | Settings → Developer settings → OAuth Apps | `OIP_GITHUB_ID`、`OIP_GITHUB_SECRET` |
| Apple | Apple Developer，创建 Services ID 和 Sign in with Apple 密钥 | `OIP_APPLE_ID`（Services ID）、`OIP_APPLE_TEAM`、`OIP_APPLE_KEY_ID`、`OIP_APPLE_KEY`（.p8 文件内容，换行写成 `\n`） |

Google、Microsoft 和 GitHub 可以在本机测试，将 `OIP_PUBLIC_URL` 设为 `http://localhost:端口`，并用同一地址打开网站。Apple 需要付费开发者账号和 HTTPS 正式域名，不能在本机测试。

一个渠道的几项设置要么都填，要么都留空。只填一部分时，API 不会启动，并提示缺少的设置。

## 账号规则

- 首次使用第三方登录时会创建新账号，并提示设置昵称。GitHub 用户默认沿用 GitHub 登录名，其他渠道分配一个随机用户名。
- 已有账号先用密码登录，再点右上角头像，在“登录方式”中绑定。平台不会按邮箱自动合并账号。
- 一个第三方账号只能绑定一个用户。没有设置密码的账号，不能解绑最后一种登录方式。
- 平台只保存登录渠道和对方平台的账号编号，不保存邮箱、头像或访问令牌。
