"""SQLite 数据库操作 (v2)

改动：
- matched 默认 1（全量保留）
- 新增 get_recent_without_detail() 替代 get_unpushed()
- query_activities 移除强制 matched=1 条件
"""

import sqlite3
import os
from datetime import datetime, timedelta

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sdu_activities.db")


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_db()
    conn.execute("""
        CREATE TABLE IF NOT EXISTS announcements (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            source TEXT NOT NULL,
            date TEXT NOT NULL,
            link TEXT NOT NULL,
            full_text TEXT DEFAULT '',
            ai_summary TEXT DEFAULT '',
            matched INTEGER DEFAULT 1,
            first_seen TEXT NOT NULL,
            pushed INTEGER DEFAULT 0
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS fetch_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            run_at TEXT NOT NULL,
            total_fetched INTEGER DEFAULT 0,
            new_matched INTEGER DEFAULT 0,
            errors TEXT DEFAULT ''
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_date ON announcements(date)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_source ON announcements(source)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_matched ON announcements(matched)")
    conn.commit()
    conn.close()


def upsert_announcement(item):
    conn = get_db()
    conn.execute("""
        INSERT OR IGNORE INTO announcements (id, title, source, date, link, full_text, ai_summary, matched, first_seen, pushed)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        item["id"], item["title"], item["source"], item["date"], item["link"],
        item.get("full_text", ""), item.get("ai_summary", ""),
        item.get("matched", 1),
        item.get("first_seen", datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
        item.get("pushed", 0)
    ))
    conn.commit()
    conn.close()


def update_full_text(ann_id, full_text):
    conn = get_db()
    conn.execute("UPDATE announcements SET full_text = ? WHERE id = ?", (full_text, ann_id))
    conn.commit()
    conn.close()


def update_ai_summary(ann_id, ai_summary):
    conn = get_db()
    conn.execute("UPDATE announcements SET ai_summary = ? WHERE id = ?", (ai_summary, ann_id))
    conn.commit()
    conn.close()


def mark_pushed(ann_id):
    conn = get_db()
    conn.execute("UPDATE announcements SET pushed = 1 WHERE id = ?", (ann_id,))
    conn.commit()
    conn.close()


def is_new(ann_id):
    conn = get_db()
    row = conn.execute("SELECT 1 FROM announcements WHERE id = ?", (ann_id,)).fetchone()
    conn.close()
    return row is None


def get_recent_without_detail(limit=50):
    """获取最近新增但还没有 full_text 的条目"""
    conn = get_db()
    rows = conn.execute(
        "SELECT * FROM announcements WHERE full_text = '' OR full_text IS NULL "
        "ORDER BY date DESC LIMIT ?",
        (limit,)
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def query_activities(date_from=None, date_to=None, keyword=None, source=None, page=1, per_page=20):
    """查询活动列表（全量，不再限制 matched=1）"""
    conn = get_db()
    conditions = ["1=1"]
    params = []

    if date_from:
        conditions.append("date >= ?")
        params.append(date_from)
    if date_to:
        conditions.append("date <= ?")
        params.append(date_to)
    if keyword:
        conditions.append("(title LIKE ? OR full_text LIKE ? OR ai_summary LIKE ?)")
        kw = f"%{keyword}%"
        params.extend([kw, kw, kw])
    if source:
        conditions.append("source = ?")
        params.append(source)

    where = " AND ".join(conditions)
    offset = (page - 1) * per_page

    rows = conn.execute(
        f"SELECT * FROM announcements WHERE {where} ORDER BY date DESC LIMIT ? OFFSET ?",
        params + [per_page, offset]
    ).fetchall()

    total = conn.execute(
        f"SELECT COUNT(*) FROM announcements WHERE {where}", params
    ).fetchone()[0]

    conn.close()
    return [dict(r) for r in rows], total


def get_activity(ann_id):
    conn = get_db()
    row = conn.execute("SELECT * FROM announcements WHERE id = ?", (ann_id,)).fetchone()
    conn.close()
    return dict(row) if row else None


def get_sources():
    conn = get_db()
    rows = conn.execute(
        "SELECT source, COUNT(*) as cnt FROM announcements GROUP BY source ORDER BY cnt DESC"
    ).fetchall()
    conn.close()
    return [{"name": r["source"], "count": r["cnt"]} for r in rows]


def get_recent_dates(days=30):
    conn = get_db()
    rows = conn.execute(
        "SELECT DISTINCT date FROM announcements ORDER BY date DESC LIMIT ?", (days,)
    ).fetchall()
    conn.close()
    return [r["date"] for r in rows]


def log_fetch(total, new_matched, errors=""):
    conn = get_db()
    conn.execute(
        "INSERT INTO fetch_log (run_at, total_fetched, new_matched, errors) VALUES (?, ?, ?, ?)",
        (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), total, new_matched, errors)
    )
    conn.commit()
    conn.close()


def clean_old_data(keep_days=90):
    """删除超过 keep_days 天的旧数据，每个 source 至少保留 keep_min 条"""
    cutoff = (datetime.now() - timedelta(days=keep_days)).strftime("%Y-%m-%d")
    keep_min = 2  # 每个 source 至少保留的条数
    conn = get_db()
    # 1. 找出所有过期的 source
    sources = conn.execute(
        "SELECT DISTINCT source FROM announcements WHERE date < ?", (cutoff,)
    ).fetchall()
    deleted = 0
    for (src,) in sources:
        # 2. 该 source 过期记录，按 date DESC 排序
        old_rows = conn.execute(
            "SELECT id, date FROM announcements WHERE source=? AND date < ? ORDER BY date DESC",
            (src, cutoff)
        ).fetchall()
        # 3. 保留前 keep_min 条，其余删除
        if len(old_rows) > keep_min:
            to_delete = [r[0] for r in old_rows[keep_min:]]
            for rid in to_delete:
                conn.execute("DELETE FROM announcements WHERE id=?", (rid,))
                deleted += 1
    conn.commit()
    conn.close()
    # VACUUM 需要独占连接，避免锁冲突
    try:
        vconn = sqlite3.connect(DB_PATH, timeout=30)
        vconn.execute("VACUUM")
        vconn.close()
    except Exception as e:
        print(f"VACUUM failed: {e}")
    return deleted


init_db()
