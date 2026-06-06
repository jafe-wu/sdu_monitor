# sdu_monitor — 山东大学活动智能监控系统

全自动抓取山大 6 个官方网站 + 4 个微信公众号的活动公告，AI 提取关键信息，按保研综测加分细则打分，生成日报推送到微信。

## 功能

- 🔍 **6 网站 + 4 公众号**自动抓取，跨源去重
- 🤖 **DeepSeek AI** 提取截止日期/地点/报名方式等结构化信息
- 🏅 **P7 综测评分系统** (0-100分)：创新素养(45) + 劳动素养(25) + 文艺(15) + 身心(15)
- 📋 **Web 面板**：活动墙、评分展示、日历热力图、全文搜索、日报生成
- 📤 **OpenClaw** 直推微信 (或 Server酱)
- ⏰ **定时自动**: 每天 08:05 抓取，08:30 + 12:30 推送

## 架构

```
config.json → scraper.py (抓取) → database.py (SQLite) → ai_summary.py (DeepSeek)
                                                           ↓
Web 面板 (Flask) ← app.py + templates/            daily_push.py (评分/推送)
                                                           ↓
                                                    OpenClaw → 微信
```

## 快速开始

### 1. 环境

```bash
pip install -r requirements.txt
# 需要: flask, requests, pymysql (可选, 用于 WeRSS MySQL)
```

### 2. 配置

```bash
cp config.example.json config.json
# 编辑 config.json 填入:
#   - llm_api_key: DeepSeek API Key
#   - server_chan_key: Server酱 Key (可选)
#   - werss_mysql: WeRSS MySQL 连接串 (可选)
```

### 3. 启动

```bash
# Web 面板
python3 app.py
# → http://127.0.0.1:8899

# 手动抓取
curl -X POST http://127.0.0.1:8899/api/refresh

# 生成并推送日报
python3 daily_push.py
```

### 4. Cron 定时任务

```
# 每天 08:05 抓取
5 8 * * * curl -s -X POST http://localhost:8899/api/refresh
# 每天 08:30 和 12:30 推送
30 8 * * * python3 /path/to/daily_push.py
30 12 * * * python3 /path/to/daily_push.py
# 每周日清理 90 天前数据
30 3 * * 0 cd /path/to && python3 -c "import database; database.clean_old_data(90)"
```

## API 端点

| 端点 | 方法 | 说明 |
|---|---|---|
| `/` | GET | Web 面板 |
| `/api/activities` | GET | 活动列表 (?keyword=&source=&date_from=&page=) |
| `/api/activity/<id>` | GET | 活动详情 + AI 数据 |
| `/api/scores` | GET | 综测评分列表 |
| `/api/report` | GET | 生成日报 Markdown |
| `/api/refresh` | POST | 触发抓取 |
| `/api/status` | GET | 系统状态 |
| `/api/push_openclaw` | POST | 推送到微信 |

## 评分系统 (P7)

基于山大保研综测加分细则，100分制：

| 维度 | 分值 | 说明 |
|---|---|---|
| 创新素养 | 45 | 竞赛/论文/专利, A类国赛直接 90+ |
| 劳动素养 | 25 | 志愿服务/支教/西部计划 |
| 文艺素养 | 15 | 音乐节/艺术比赛 |
| 身心素养 | 15 | 体育比赛/心理活动 |

专业相关度调整: ±30 (控制/自动化/AI方向加分)

## 项目结构

```
sdu_monitor/
├── app.py              # Flask Web 服务 + API
├── scraper.py          # 6 个山大网站爬虫
├── database.py         # SQLite ORM (announcements + fetch_log)
├── daily_push.py       # 综测评分 + 日报生成 + 推送 (可导入)
├── ai_summary.py       # DeepSeek JSON 结构化提取
├── push.py             # 旧推送模块
├── cron_fetch.py       # 独立抓取脚本
├── export_report.py    # 导出工具
├── obsidian_writer.py  # Obsidian 集成
├── templates/index.html # Web 面板前端
├── config.example.json  # 配置模板
└── requirements.txt     # Python 依赖
```

## 给 AI 助手的上下文 (CLAUDE.md)

本项目专为 AI 辅助开发设计。如果你是 Claude/ChatGPT/Copilot，请先阅读 [CLAUDE.md](CLAUDE.md) 了解代码约定和架构。
