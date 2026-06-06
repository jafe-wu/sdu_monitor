#!/usr/bin/env python3
"""
导出今日公告为 Markdown → OpenCLaw 可读取
每天 8:05 由 cron 执行（在抓取完成后）
"""
import sys
sys.path.insert(0, "/opt/sdu_monitor")
import database as db
from datetime import datetime

OUTPUT = "/opt/sdu_monitor/daily_report.md"

today = datetime.now().strftime("%Y-%m-%d")
rows, _ = db.query_activities(date_from=today, per_page=200)

if not rows:
    with open(OUTPUT, "w", encoding="utf-8") as f:
        f.write(f"# 山大今日公告 ({today})\n\n今日暂无新公告。\n")
    print("0 items, empty report written.")
    sys.exit(0)

lines = [
    f"# 山大今日新公告 ({today})",
    "",
    f"共抓取到 {len(rows)} 条新公告。请逐个阅读标题和正文摘要，帮我做以下判断：",
    "",
    "## 筛选规则",
    "- **需要行动**：报名未截止的比赛/竞赛、正在招募的成员/志愿者、即将举办的讲座/论坛",
    "- **仅供参考**：已结束活动的报道、评选结果公示、无报名环节的行政通知",
    "- **跳过**：纯公示/结果公布、与我无关的毕业/资助/贷款通知",
    "",
    "## 输出格式",
    "筛选完后，用以下格式通过 Server酱 API 推送：",
    "",
    "```",
    "🔴 需要报名（X条）",
    "- [标题](链接) — 截止: XX月XX日 | XX地点",
    "",
    "🟡 值得关注（X条）",
    "- [标题](链接) — XX月XX日 XX:XX | XX地点",
    "",
    "⚪ 资讯速览（X条）",
    "- [标题](链接)",
    "",
    "💡 推荐理由：简要说明为什么值得参加",
    "```",
    "",
    "## Server酱推送方式",
    "POST https://sctapi.ftqq.com/SCT356622Tlk1UX7SLpkk07wCmFVr5rGUe.send",
    "title=【{today} 山大精选活动】",
    "desp=上述 Markdown 内容",
    "",
    "---",
    "",
]

for i, r in enumerate(rows, 1):
    lines.append(f"### {i}. [{r['source']}] {r['title']}")
    lines.append(f"- 日期: {r['date']} | [原文链接]({r['link']})")
    if r.get("full_text"):
        lines.append(f"- 内容: {r['full_text'][:800]}")
    lines.append("")

with open(OUTPUT, "w", encoding="utf-8") as f:
    f.write("\n".join(lines))

print(f"{len(rows)} items written to {OUTPUT}")
