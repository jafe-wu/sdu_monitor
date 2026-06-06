"""山东大学活动监控 - Web 服务 (v2: 只搬运不筛选)

核心变更：
1. scraper 只搬运，全部入库 matched=1
2. 筛选/分类逻辑全部下沉到 daily_push.py / processor.py
3. AI 摘要照做（全量），推送由 downstream 决定
"""
import json
import os
import threading
from datetime import datetime

from flask import Flask, request, jsonify, render_template

import database as db
import scraper
import ai_summary
from daily_push import score_activity

app = Flask(__name__)

CONFIG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json")


def load_config():
    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        config = json.load(f)
    # 密钥优先从环境变量读取
    for key in ("llm_api_key", "webhook_url", "server_chan_key"):
        env_val = os.environ.get(f"SDU_{key.upper()}", "")
        if env_val:
            config[key] = env_val
    return config


def run_fetch(config):
    """执行一次完整的抓取+AI摘要流程（不做关键词筛选，全部入库）"""
    errors = []
    sources = config["sources"]
    api_key = config.get("llm_api_key", "")
    api_base = config.get("llm_api_base", "https://api.deepseek.com")
    model = config.get("llm_model", "deepseek-chat")

    # 1. Scrape all sources — 纯搬运
    all_items = scraper.scrape_all(sources)
    if not all_items:
        errors.append("所有页面抓取失败")
        db.log_fetch(0, 0, "; ".join(errors))
        return 0, 0, errors

    total = len(all_items)
    new_count = 0

    for item in all_items:
        if not db.is_new(item["id"]):
            continue
        new_count += 1
        # 全部标记 matched=1（不再做关键词过滤）
        item["matched"] = 1
        item["first_seen"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        item["pushed"] = 0
        item["full_text"] = ""
        item["ai_summary"] = ""
        db.upsert_announcement(item)

    db.log_fetch(total, new_count, "; ".join(errors) if errors else "")
    print(f"  抓取完成: {total} 条, 新增 {new_count} 条")

    # 2. Fetch detail + AI summary 只对新增的（全量，不限 matched）
    new_items = db.get_recent_without_detail(limit=50)
    for item in new_items:
        src_cfg = next((s for s in sources if s["name"] == item["source"]), None)
        src_type = src_cfg["type"] if src_cfg else "unknown"

        # Fetch detail
        if not item.get("full_text"):
            print(f"  获取详情: {item['title'][:50]}...")
            full_text = scraper.fetch_detail(item["link"], src_type)
            if full_text:
                db.update_full_text(item["id"], full_text)
                item["full_text"] = full_text

        # AI summary
        if api_key and item.get("full_text") and not item.get("ai_summary"):
            print(f"  AI 摘要: {item['title'][:50]}...")
            summary = ai_summary.summarize(
                api_key, api_base, model,
                item["title"], item["full_text"]
            )
            if summary:
                db.update_ai_summary(item["id"], json.dumps(summary, ensure_ascii=False))

    return total, new_count, errors


# ---------------------------------------------------------------------------
# Web routes
# ---------------------------------------------------------------------------

@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/activities")
def api_activities():
    date_from = request.args.get("date_from")
    date_to = request.args.get("date_to")
    keyword = request.args.get("keyword")
    source = request.args.get("source")
    page = int(request.args.get("page", 1))
    per_page = int(request.args.get("per_page", 20))

    rows, total = db.query_activities(date_from, date_to, keyword, source, page, per_page)

    for row in rows:
        if row.get("ai_summary"):
            try:
                row["ai_data"] = json.loads(row["ai_summary"])
            except Exception:
                row["ai_data"] = {}

    return jsonify({
        "activities": rows,
        "total": total,
        "page": page,
        "per_page": per_page,
        "total_pages": (total + per_page - 1) // per_page,
    })


@app.route("/api/activity/<path:ann_id>")
def api_activity(ann_id):
    row = db.get_activity(ann_id)
    if not row:
        return jsonify({"error": "Not found"}), 404
    if row.get("ai_summary"):
        try:
            row["ai_data"] = json.loads(row["ai_summary"])
        except Exception:
            row["ai_data"] = {}
    return jsonify(row)


@app.route("/api/sources")
def api_sources():
    return jsonify(db.get_sources())


@app.route("/api/today_report")
def api_today_report():
    """返回今日新公告的 Markdown 供下游消费"""
    today = datetime.now().strftime("%Y-%m-%d")
    rows, _ = db.query_activities(date_from=today, per_page=200)

    if not rows:
        return "今日暂无新公告。", 200, {"Content-Type": "text/plain; charset=utf-8"}

    lines = [f"# 山大今日公告 ({today})\n"]
    lines.append(f"共 {len(rows)} 条\n---\n")

    for r in rows:
        lines.append(f"## [{r['source']}] {r['title']}")
        lines.append(f"- 日期: {r['date']}")
        lines.append(f"- 链接: {r['link']}")
        if r.get("full_text"):
            lines.append(f"- 正文: {r['full_text'][:500]}")
        lines.append("")

    return "\n".join(lines), 200, {"Content-Type": "text/plain; charset=utf-8"}


@app.route("/api/dates")
def api_dates():
    return jsonify(db.get_recent_dates(60))


@app.route("/api/refresh", methods=["POST"])
def api_refresh():
    config = load_config()

    def run():
        print(f"\n{'='*50}")
        print(f"刷新 — {datetime.now()}")
        run_fetch(config)
        print(f"{'='*50}\n")

    threading.Thread(target=run).start()
    return jsonify({"status": "started", "message": "抓取任务已在后台启动"}), 202


@app.route("/api/scores")
def api_scores():
    """返回所有未评分活动的综测评分"""
    rows, _ = db.query_activities(per_page=200)
    scored = []
    for row in rows:
        score, category, tags = score_activity(row["title"], row.get("full_text", ""))
        row["score"] = score
        row["score_category"] = category
        row["score_tags"] = tags
        scored.append(row)
    scored.sort(key=lambda x: -x["score"])
    return jsonify({"activities": scored, "total": len(scored)})


@app.route("/api/status")
def api_status():
    conn = db.get_db()
    total = conn.execute("SELECT COUNT(*) FROM announcements").fetchone()[0]
    recent = conn.execute(
        "SELECT COUNT(*) FROM announcements WHERE date >= date('now', '-7 days')"
    ).fetchone()[0]
    last_fetch = conn.execute("SELECT * FROM fetch_log ORDER BY id DESC LIMIT 1").fetchone()
    conn.close()
    return jsonify({
        "total_activities": total,
        "recent_7d": recent,
        "last_fetch": dict(last_fetch) if last_fetch else None,
    })


@app.route("/api/obsidian/add_todo", methods=["POST"])
def api_obsidian_add_todo():
    data = request.get_json(force=True)
    if not data:
        return jsonify({"ok": False, "error": "需要 JSON body"}), 400
    date_str = data.get("date", "").strip()
    todo_text = data.get("todo", "").strip()
    if not date_str:
        return jsonify({"ok": False, "error": "缺少 date 字段 (YYYY-MM-DD)"}), 400
    if not todo_text:
        return jsonify({"ok": False, "error": "缺少 todo 字段"}), 400

    import obsidian_writer
    ok, msg, path = obsidian_writer.add_todo(date_str, todo_text)
    return jsonify({"ok": ok, "message": msg, "path": path})


@app.route("/api/obsidian/todos")
def api_obsidian_todos():
    import obsidian_writer
    date_str = request.args.get("date", "").strip()
    if not date_str:
        return jsonify({"ok": False, "error": "缺少 date 参数 (YYYY-MM-DD)"}), 400
    todos, info = obsidian_writer.list_todos(date_str)
    if todos is None:
        return jsonify({"ok": False, "error": info}), 400
    return jsonify({"ok": True, "date": date_str, "todos": todos, "source": info})


@app.route("/api/report")
def api_report():
    """实时生成日报 Markdown"""
    from daily_push import (
        score_activity, score_emoji, score_bar,
        COARSE_KW, RED_KW, RED_BLACKLIST, LECTURE_KW, DONE_KW,
        HARD_SKIP, WERSS_HARD_SKIP, is_same_activity, normalize_title,
    )
    from datetime import datetime as dt, timedelta

    today = dt.now()
    date_str = today.strftime("%m/%d")
    today_str = today.strftime("%Y-%m-%d")

    # Get recent activities from DB
    rows, _ = db.query_activities(date_from=(today - timedelta(days=7)).strftime("%Y-%m-%d"), per_page=200)

    # Score and filter
    red = []; yellow = []; grey = []; other = []
    for row in rows:
        title = row["title"]
        text = row.get("full_text", "")[:2000]
        if any(kw in title for kw in HARD_SKIP): continue

        in_coarse = any(kw in title for kw in COARSE_KW)
        if not in_coarse: continue

        is_red = any(kw in title for kw in RED_KW) and not any(kw in title for kw in RED_BLACKLIST)
        is_lecture = any(kw in title for kw in LECTURE_KW)
        is_past = any(kw in title for kw in DONE_KW)
        is_reported = ("举办" in title or "举行" in title) and not is_red

        score, category, tags = score_activity(title, text)
        item = {"title": title, "source": row["source"], "date": row["date"],
                "link": row["link"], "score": score, "category": category, "tags": tags}

        if is_red and not is_past: red.append(item)
        elif is_lecture and row["date"] >= today_str: yellow.append(item)
        elif is_past or is_reported: grey.append(item)
        else: other.append(item)

    red.sort(key=lambda x: -x["score"])
    yellow.sort(key=lambda x: -x["score"])

    lines = [f"## 📋 山大活动速览 — {date_str}\n"]

    if red:
        lines.append("### 🔴 需要报名/参与")
        for item in red:
            lines.append(f"**{score_emoji(item['score'])} [{item['source']}] {item['title'][:50]}**")
            lines.append(f"🏅 {item['score']}/100 {score_bar(item['score'])}")
            lines.append(f"📅 {item['date']} | [详情]({item['link']})\n")

    if yellow:
        lines.append("### 🟡 讲座/论坛")
        for item in yellow:
            lines.append(f"📖 [{item['source']}] {item['title'][:50]}")
            lines.append(f"🏅 {item['score']}/100 | 📅 {item['date']} | [详情]({item['link']})\n")

    if grey:
        lines.append(f"### ⚪ 资讯速览 ({len(grey)} 条)")

    lines.append(f"\n🔴{len(red)} 🟡{len(yellow)} ⚪{len(grey)}")
    lines.append("💡 基于山大保研综测加分细则评分")

    return "\n".join(lines), 200, {"Content-Type": "text/plain; charset=utf-8"}


@app.route("/api/push_openclaw", methods=["POST"])
def api_push_openclaw():
    """通过 OpenClaw CLI 推送到微信"""
    data = request.get_json(force=True)
    if not data:
        return jsonify({"ok": False, "error": "需要 JSON body"}), 400
    message = data.get("message", "").strip()
    if not message:
        return jsonify({"ok": False, "error": "缺少 message 字段"}), 400

    import subprocess, threading
    WECHAT_USER = "o9cq805A3CQQP_FhXPE-P26W1wb8@im.wechat"

    def do_push():
        try:
            subprocess.run(
                ["openclaw", "agent", "--agent", "main", "--channel", "openclaw-weixin",
                 "--reply-account", "6bf034debfd3-im-bot", "--reply-to", WECHAT_USER,
                 "--deliver", "--message", msg, "--timeout", "60"],
                capture_output=True, text=True, timeout=90
            )
        except Exception:
            pass

    msg = message
    threading.Thread(target=do_push).start()
    return jsonify({"ok": True, "message": "推送任务已提交，稍后送达微信"})


if __name__ == "__main__":
    config = load_config()
    host = config.get("server_host", "0.0.0.0")
    port = config.get("server_port", 8899)

    print(f"\n山大活动监控 v2 启动: http://{host}:{port}")
    print(f"数据库: {db.DB_PATH}")
    print()

    threading.Thread(target=lambda: run_fetch(config)).start()

    app.run(host=host, port=port, debug=False)
