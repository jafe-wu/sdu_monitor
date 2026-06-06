# CLAUDE.md — sdu_monitor AI 开发指南

## 项目概述

山东大学活动智能监控系统。自动抓取 6 个山大官方网站 + 4 个微信公众号的活动公告，AI 提取关键信息，按保研综测加分细则打分，生成日报推送到微信。

## 核心架构

```
config.json → scraper.py → database.py (SQLite: announcements + fetch_log)
                ↓                    ↓
           ai_summary.py      app.py (Flask :8899)
           (DeepSeek)              ↓
                           daily_push.py (评分+推送)
                                ↓
                    OpenClaw CLI → 微信
```

## 数据库

SQLite 单文件 `sdu_activities.db`，两张表：

- `announcements`: id, title, source, date, link, full_text, ai_summary(JSON), matched, first_seen, pushed
- `fetch_log`: id, run_at, total_fetched, new_matched, errors

`database.py` 的 `init_db()` 在 import 时自动执行。所有操作通过模块函数（不是 ORM 类）。

## 评分系统 (daily_push.py)

`score_activity(title, text) → (score:0-100, category:str, tags:list)`

模块顶层定义：`A_COMPETITION_KW`, `B_COMPETITION_KW`, `MAJOR_HIGH_KW`, `VOLUNTEER_HIGH_KW` 等常量列表。
模块可导入：`from daily_push import score_activity, score_emoji, score_bar`

**关键设计**：执行逻辑包裹在 `if __name__ == "__main__":` 中，防止 import 时触发完整推送流程。

评分维度：创新素养(45) + 专业相关度(±30) + 劳动素养(25) + 文艺(15) + 身心(15)

## API 端点 (app.py)

- `GET /` → render_template("index.html")
- `GET /api/activities?keyword=&source=&date_from=&page=&per_page=` → 分页列表
- `GET /api/activity/<id>` → 单条详情 (ai_data 字段展开)
- `GET /api/scores` → 全部活动 + 综测评分
- `GET /api/report` → 实时日报 Markdown
- `POST /api/refresh` → 后台抓取 (threading)
- `POST /api/push_openclaw` → 异步推送微信 (threading + subprocess)
- `GET /api/status` → 统计 (total, recent, last_fetch)
- `GET /api/dates` → 最近 60 天有活动的日期列表

## 前端 (templates/index.html)

纯原生 JS，无框架。核心状态变量：`currentSource`, `currentKeyword`, `currentPage`, `currentCat`。
颜色方案：山大红 `#8b1a1a`，评分绿 `#2e7d32`，评分橙 `#f57c00`。

## 配置 (config.json → config.example.json)

密钥优先从环境变量读取：`SDU_LLM_API_KEY`, `SDU_WEBHOOK_URL`, `SDU_SERVER_CHAN_KEY`
config.json 在 .gitignore 中，仓库只保留脱敏的 config.example.json

## 推送

两种方式：
1. **Server酱**: `requests.post(f"https://sctapi.ftqq.com/{KEY}.send", data={...})`
2. **OpenClaw CLI**: `openclaw agent --agent main --channel openclaw-weixin --reply-account <id> --reply-to <user> --deliver --message "..."`

## 开发约定

- Python 3.x，Flask 开发服务器
- `database.py` 的 `get_db()` 返回 `sqlite3.Row` row_factory 的连接
- scraper 新增源：在 config.json 的 `sources` 数组和 `scraper.py` 的 `scrape_all()` 中对应添加
- 评分新增维度：在 `score_activity()` 函数中添加，同时在 `RED_KW`/`LECTURE_KW`/`DONE_KW` 中更新关键词
- Web 面板改动在 `templates/index.html` 单片文件中
- cron 不要用绝对路径，使用 `cd /path/to && python3 ...` 模式
