"""Render the database reference from ORM metadata and the local interface fonts."""

import os
import sys
from html import escape
from pathlib import Path

from alembic.script import ScriptDirectory
from playwright.sync_api import sync_playwright
from sqlalchemy import UniqueConstraint
from sqlalchemy.dialects.mysql import dialect

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "docs/assets/database-schema.png"
GROUPS = (
    (
        "账号与登录",
        "#0b6759",
        (
            (
                "users 用户",
                "issued_uids 已分配的号码",
                "sessions 登录会话",
                "identities 登录绑定",
                "auth_attempts 登录限速",
                "turnstile_tokens 人机验证",
            ),
            (
                "mail_codes 邮箱验证码",
                "mail_quota 发信额度",
                "rebalance_mail 换仓邮件",
                "feedback 用户反馈",
            ),
        ),
    ),
    (
        "策略与回测",
        "#305fa3",
        (
            (
                "strategies 策略",
                "follows 关注",
                "alerts 站内通知",
                "backtest_uses 回测限量",
            ),
            ("strategy_versions 策略版本",),
            (
                "jobs 后台任务",
                "backtest_results 回测结果",
                "pending_removals 待清理文件",
            ),
        ),
    ),
    (
        "模型与额度",
        "#614b92",
        (
            (
                "model_accounts 模型设置",
                "model_connections 个人连接",
                "model_authorizations 临时授权",
            ),
            (
                "ai_platform_days 全站调用",
                "ai_platform_uses 预留与结算",
                "ai_credit_entries 额度流水",
                "ai_calls 用量",
            ),
        ),
    ),
    (
        "每日结果与模拟投资",
        "#9d511c",
        (
            (
                "daily_state 更新状态",
                "daily_logs 更新日志",
                "portfolio_closes 每日结算",
                "shared_results 公开结果",
            ),
            (
                "wallets 模拟账户",
                "paper_accounts 模拟投资",
                "sold_investments 已卖出归档",
            ),
        ),
    ),
    (
        "论坛",
        "#88395f",
        (
            (
                "posts 帖子与回复",
                "post_likes 点赞",
                "post_mentions 提及策略",
                "media 附件",
                "comments 旧版评论",
            ),
        ),
    ),
)

STYLE = """
*{box-sizing:border-box}body{color:#171715;background:#faf9f5;margin:0;padding:42px;width:2560px;
font:17px 'OIP Sans','OIP Han Sans',sans-serif;font-variant-numeric:tabular-nums}
header,aside,h2,h3,p{display:flex;align-items:center;gap:10px;margin:0}
header{justify-content:space-between;margin-bottom:34px}
h1{font-size:43px;letter-spacing:-1px;margin:0 0 6px}
aside{gap:12px;color:#48453e}small{font-size:18px;color:#605d56}
main{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:24px}
section{border:1px solid #dcd8cd;background:#f1efe8;padding:18px;border-radius:22px}
h2{font-size:24px;color:var(--c);margin:2px 3px 16px;gap:12px}
h2 i{font-weight:500;font-size:18px;border-right:1px solid #c8c4b8;padding-right:12px}
i{font-style:normal}.cols{display:grid;gap:20px}
article{border:1px solid #dcd8cd;border-radius:12px;overflow:hidden;background:white}
article+article{margin-top:16px}
h3{background:var(--c);justify-content:space-between;color:white;font-size:17px;height:43px;padding:0 14px;font-weight:500}
code{font:500 17px 'OIP Sans',sans-serif;letter-spacing:.3px}
p{padding:0 12px;height:29px;font-size:15px;gap:5px;border-bottom:1px solid #eeece4}
p:last-child{border:0}p code{font-size:15px}
em{font-size:14px;margin-left:auto;font-style:normal;color:#66635a;white-space:nowrap}
em.fk{color:var(--c);font-weight:600}
b{font:600 12px 'OIP Sans';border-radius:5px;background:#20201f;color:white;padding:1px 5px}
b.f{color:var(--c,#315f9f);background:#fff;border:1px solid}b.u{color:#534c38;background:#eee9d8}
"""


def keys(column):
    labels = []
    if column.primary_key:
        labels.append("<b>PK</b>")
    if column.foreign_keys:
        labels.append('<b class="f">FK</b>')
    if column.unique or any(
        isinstance(c, UniqueConstraint)
        and len(c.columns) == 1
        and column in list(c.columns)
        for c in column.table.constraints
    ):
        labels.append('<b class="u">UK</b>')
    return "".join(labels)


def card(table, title):
    rows = []
    for column in table.c:
        kind = column.type.compile(dialect=dialect()).lower().replace("integer", "int")
        target = next(iter(column.foreign_keys), None)
        right = (
            f'<em class="fk">→ {target.target_fullname}</em>'
            if target
            else f"<em>{escape(kind)}</em>"
        )
        rows.append(
            f"<p><code>{column.name}{'?' if column.nullable else ''}</code>{keys(column)}{right}</p>"
        )
    return (
        f"<article><h3><code>{table.name}</code>{title}</h3>{''.join(rows)}</article>"
    )


def document(tables, head):
    groups = []
    remaining = set(tables)
    for number, (title, color, columns) in enumerate(GROUPS, start=1):
        parts = []
        for column in columns:
            cards = []
            for label in column:
                name, caption = label.split(" ")
                remaining.remove(name)
                cards.append(card(tables[name], caption))
            parts.append("<div>" + "".join(cards) + "</div>")
        count = len(columns)
        groups.append(f"""<section style="--c:{color};grid-column:span {count}">
            <h2><i>0{number}</i>{title}</h2>
            <div class="cols" style="grid-template-columns:repeat({count},minmax(0,1fr))">{"".join(parts)}</div>
        </section>""")
    if remaining:
        raise ValueError(f"Missing tables: {sorted(remaining)}")
    return f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
        <link rel="stylesheet" href="{(ROOT / "web/fonts/fonts.css").as_uri()}">
        <style>{STYLE}</style></head><body>
        <header><div><h1>OpenInvestPilot 数据库表结构</h1>
        <small>MySQL 8.0.36　·　版本 {head}　·　{len(tables)} 张表　·　{sum(len(t.c) for t in tables.values())} 个字段</small></div>
        <aside><b>PK</b>主键 <b class="f">FK</b>外键 <b class="u">UK</b>唯一　 ? 可空　 → 关联表和字段</aside></header>
        <main>{"".join(groups)}</main></body></html>"""


def main():
    # Import model definitions with an inert URL. No engine connections.
    sys.path.insert(0, str(ROOT / "backend"))
    os.environ.update(
        OIP_DB_HOST="", DATABASE_URL=f"sqlite+aiosqlite:///{ROOT}/unused.db"
    )
    from oip.db import Base

    head = ScriptDirectory(str(ROOT / "backend/migrations")).get_current_head()
    html = document(Base.metadata.tables, head)
    with sync_playwright() as driver:
        browser = driver.chromium.launch(channel=os.getenv("OIP_UI_BROWSER") or None)
        page = browser.new_page(
            viewport={"width": 2560, "height": 1440}, device_scale_factor=2
        )
        page.route(
            "**/*",
            lambda r: (
                r.continue_() if r.request.url.startswith("file:///") else r.abort()
            ),
        )
        page.goto((ROOT / "web/fonts/fonts.css").as_uri())
        page.set_content(html)
        page.evaluate("document.fonts.ready")
        assert page.locator("article").count() == len(Base.metadata.tables)
        assert page.evaluate(
            "Array.from(document.querySelectorAll('h3,p')).every(e=>e.scrollWidth<=e.clientWidth)"
        )
        page.screenshot(path=OUTPUT, full_page=True)
        browser.close()


if __name__ == "__main__":
    main()
