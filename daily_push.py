#!/usr/bin/env python3
"""每日活动筛选 + 推送脚本 v6 — 模块化版本
上游: SDU Monitor + WeRSS  | 输出: Merge → Dedupe → Score → Push
可导入: from daily_push import score_activity, score_emoji, score_bar
"""

import sys, json, requests, re, os
from datetime import datetime, timedelta
import sqlite3

try:
    import pymysql; from pymysql.cursors import DictCursor
    HAS_PYMYSQL = True
except ImportError:
    HAS_PYMYSQL = False

CONFIG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json")
with open(CONFIG_PATH, "r", encoding="utf-8") as f:
    CONFIG = json.load(f)
for key in ("llm_api_key", "webhook_url", "server_chan_key"):
    env_val = os.environ.get(f"SDU_{key.upper()}", "")
    if env_val:
        CONFIG[key] = env_val

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sdu_activities.db")
WERSS_DB = CONFIG.get("werss_db", "/tmp/werss-data/data/db.db")
WERSS_MYSQL = CONFIG.get("werss_mysql", "")
SERVER_CHAN_KEY = CONFIG.get("server_chan_key", "")
WERSSES = CONFIG.get("werss_mps", {})

# ── Utility ──
def normalize_title(t):
    t = re.sub(r'\s+|[　｜丨|【】「」《》\-\—,:：，。；！？、· ]', '', t.lower())
    for p in ['关于', '关于开展', '关于举办', '关于组织', '关于做好']:
        if t.startswith(p): t = t[len(p):]
    for s in ['的通知', '的公告', '的通告']:
        if t.endswith(s): t = t[:-len(s)]
    return t[:50]

def extract_deadline(title, full_text, now_year):
    text = (title or "") + " " + (full_text or "")[:3000]
    candidates = []
    patterns = [
        r'截止[日期时间为]*[:：\s]*(\d{4})\s*[年/-]\s*(\d{1,2})\s*[月/-]\s*(\d{1,2})\s*日?',
        r'截止[日期时间为]*[:：\s]*?(\d{1,2})\s*月\s*(\d{1,2})\s*日',
        r'报名截[止至].*?(\d{1,2})\s*月\s*(\d{1,2})\s*日',
        r'请于\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日',
        r'[起至]\s*(\d{4})\s*[年/\-]\s*(\d{1,2})\s*[月/\-]\s*(\d{1,2})\s*日',
        r'(\d{1,2})\s*月\s*(\d{1,2})\s*日[之以前]',
        r'(\d{1,2})[./]\s*(\d{1,2})\s*截',
        r'(\d{1,2})月\s*(\d{1,2})\s*日\s*截',
    ]
    for pat in patterns:
        for m in re.finditer(pat, text):
            try:
                if len(m.groups()) == 3:
                    y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
                else:
                    y, mo, d = now_year, int(m.group(1)), int(m.group(2))
                if 1 <= mo <= 12 and 1 <= d <= 31 and 2020 <= y <= now_year + 1:
                    candidates.append(datetime(y, mo, d))
            except: continue
    if candidates: return min(candidates)
    m = re.search(r'(\d{1,2})月(\d{1,2})日', title or "")
    if m:
        try:
            mo, d = int(m.group(1)), int(m.group(2))
            if 1 <= mo <= 12 and 1 <= d <= 31: return datetime(now_year, mo, d)
        except: pass
    return None

def is_same_activity(a, b):
    return normalize_title(a["title"]) == normalize_title(b["title"])

# ── Scoring ──
A_COMPETITION_KW = ["中国国际大学生创新大赛","互联网+大学生创新创业","挑战杯","全国大学生数学建模","全国大学生电子设计","全国大学生智能汽车","全国大学生软件创新","全国大学生节能减排","全国大学生创新创业","ACM","ICPC","国际大学生程序设计竞赛","大学生创新创业训练计划","iCAN","创青春"]
B_COMPETITION_KW = ["蓝桥杯","大学生机械创新","大学生市场调查","大学生结构设计","大学生广告艺术","大学生英语系列赛","外研社杯","大学生化学实验","大学生物理实验","大学生计算机设计","大学生生命科学","大学生光电设计","大学生信息安全","中美青年创客","华灿奖"]
COMPETITION_GENERIC_KW = ["程序设计竞赛","创新大赛","创赛","单片机","宏晶杯","学以致用","码呀码","软件创新","程序竞赛"]
MAJOR_HIGH_KW = ["机器人","控制","自动化","智能车","电子设计","单片机","嵌入式","编程","深度学习","视觉","AI","人工智能","飞控","无人机","激光雷达","SLAM","运动控制","PID","传感"]
MAJOR_MID_KW = ["软件","程序设计","计算机","算法","数学建模","数据","信号处理","通信","接口","总线"]
MAJOR_LOW_KW = ["材料","化工","药学","医学","临床","生物","环境","地质","考古","外国语言","历史","哲学","文科","法学","经济学","管理"]
HUMANITIES_KW = ["哲学","宗教学","佛","道","敦煌","文学史","考古","历史系","天人讲堂","艺术史","文化研究"]
VOLUNTEER_HIGH_KW = ["西部计划","支教","成仿吾英才班","志愿者招募","乡村振兴"]
VOLUNTEER_MID_KW = ["社会实践","见习","调研","志愿者","志愿服务","公益"]

def score_activity(title, text=""):
    """Returns (score:0-100, category:str, tags:list)"""
    t = title + " " + text[:2000]
    score = 0; tags = []; category = "其他"
    a_hit = any(kw in t for kw in A_COMPETITION_KW)
    b_hit = any(kw in t for kw in B_COMPETITION_KW)
    gen_hit = any(kw in t for kw in COMPETITION_GENERIC_KW)
    is_comp = a_hit or b_hit or gen_hit or (("比赛" in t or "竞赛" in t) and not ("讲座" in t or "论坛" in t))
    if a_hit:
        is_nat = any(x in t for x in ["国赛","全国","国家","总决赛","国际","世界"])
        is_pro = any(x in t for x in ["省赛","山东省","校内选拔","选拔赛","校赛"])
        if is_nat: score += 90; tags.append("\U0001f3c6 A类国赛")
        elif is_pro: score += 80; tags.append("\U0001f525 A类选拔")
        else: score += 75; tags.append("\U0001f3c5 A类竞赛")
    elif b_hit: score += 60; tags.append("\U0001f3af B类竞赛")
    elif gen_hit or is_comp: score += 50; tags.append("\U0001f4ca 学科竞赛")
    major_high = any(kw in t for kw in MAJOR_HIGH_KW) and not any(kw in t for kw in HUMANITIES_KW)
    if any(kw in title for kw in HUMANITIES_KW) and major_high: major_high = False
    major_mid = any(kw in t for kw in MAJOR_MID_KW)
    major_low = any(kw in t for kw in MAJOR_LOW_KW)
    if major_low and major_high: major_low = False
    if major_high: score += 30; tags.append("⭐ 高度相关")
    elif major_mid: score += 15; tags.append("\U0001f539 相关")
    elif major_low: score -= 20
    vol_high = any(kw in t for kw in VOLUNTEER_HIGH_KW)
    vol_mid = any(kw in t for kw in VOLUNTEER_MID_KW)
    if vol_high: score += 70; tags.append("\U0001f31f 重要志愿")
    elif vol_mid: score += 40; tags.append("\U0001f91d 志愿服务")
    elif "成仿吾" in t: score += 80; tags.append("\U0001f31f 成仿吾英才班")
    is_lecture = any(kw in t for kw in ["讲座","论坛","讲堂","沙龙","研讨会","学术报告"])
    if is_lecture:
        base = 30
        if major_high: base += 25; tags.append("\U0001f4a1 专业对口")
        elif major_mid: base += 15
        elif major_low: base -= 10
        score += base; tags.append("\U0001f4d6 学术讲座")
    if any(kw in t for kw in ["音乐节","艺术","文艺","展演","晚会"]):
        if score == 0: score += 15
        tags.append("\U0001f3b5 文艺活动")
    if any(kw in t for kw in ["体育","运动会","球赛","马拉松"]):
        if score == 0: score += 15
        tags.append("⚽ 体育活动")
    past_kw = ["回顾","落幕","圆满举行","圆满结束","圆满成功","举行","成功举办","闭幕","成果展示","表彰"]
    if any(kw in t for kw in past_kw) and score < 50: score = max(0, score - 15)
    if score >= 80: category = "创新·高"
    elif score >= 60: category = "创新·中"
    elif score >= 40: category = "志愿服务/讲座"
    elif score >= 20: category = "学术/讲座"
    else: category = "资讯"
    return max(0, min(100, score)), category, tags

def score_bar(score):
    filled = min(8, score // 12)
    return "█" * filled + "░" * (8 - filled)

def score_emoji(score):
    if score >= 90: return "\U0001f48e"
    if score >= 70: return "\U0001f525"
    if score >= 50: return "⭐"
    if score >= 30: return "\U0001f4cc"
    return ""

# ── Filter keywords ──
HARD_SKIP = ["研究生招生","博士招生","考博","招聘","就业","求职","商学院","管理学院","新闻传播","马克思主义","考古","历史学院","马克思","政管","毕业典礼","离校","党组织","党支部","团费","揭牌","访问","代表团"]
WERSS_HARD_SKIP = ["回顾","收官","落幕","圆满举行","圆满结束","我们下次再见","精彩收官","圆满成功","成功举办","告别","再见","再会","团务补给站","团课能量站","团日分享站","心情驿站","悦动舞室","你坚持得怎么样","快来pick"]
COARSE_KW = ["比赛","竞赛","大赛","挑战杯","创赛","建模","电赛","电子设计","智能车","机器人","程序设计","ACM","蓝桥杯","单片机","宏晶杯","学以致用","码呀码","互联网+","创新大赛","讲座","论坛","讲堂","沙龙","研讨会","学术报告","院士","文渊讲堂","杏坛","报名","选拔","招募","招募令","志愿者","见习","成仿吾","征集","活动","实践","支教","西部计划","调研","音乐节"]
RED_KW = ["报名","选拔","招募","招募令","志愿者","见习","成仿吾","征集","互联网+","挑战杯","电赛","电子设计","智能车","机器人","程序设计","ACM","蓝桥杯","单片机","宏晶杯","学以致用","码呀码","数学建模","创新大赛"]
RED_BLACKLIST = ["讲座","论坛","讲堂","学术报告","公示","成绩公布","名单公布","落幕","回顾","圆满","举办","举行"]
LECTURE_KW = ["讲座","论坛","讲堂","沙龙","研讨会","学术报告","院士","文渊讲堂","杏坛"]
DONE_KW = ["公示","成绩公布","名单公布","落幕","回顾","圆满"]

# ═══════════════════════════════════════════════════════════
# Main execution — only when run directly
# ═══════════════════════════════════════════════════════════
if __name__ == "__main__":
    today = datetime.now()
    date_str = today.strftime("%m/%d")
    today_str = today.strftime("%Y-%m-%d")
    now_year = today.year

    # ── 1. Collect ──
    all_items = []
    conn = sqlite3.connect(DB_PATH); conn.row_factory = sqlite3.Row
    week_ago = (today - timedelta(days=7)).strftime("%Y-%m-%d")
    sdu_rows = conn.execute("""SELECT DISTINCT title, source, link, MAX(date) as date, full_text FROM announcements WHERE date >= ? GROUP BY title ORDER BY date DESC""", (week_ago,)).fetchall()
    conn.close()
    for r in sdu_rows:
        all_items.append({"title":r["title"],"link":r["link"],"source":r["source"],"source_type":"sdu","date":r["date"],"full_text":(r["full_text"] or "")[:3000],"publish_ts":0})
    sdu_count = len(sdu_rows)

    werss_raw = []
    try:
        if WERSS_MYSQL and HAS_PYMYSQL:
            import urllib.parse
            parsed = urllib.parse.urlparse(WERSS_MYSQL)
            c2 = pymysql.connect(host=parsed.hostname,port=parsed.port or 3306,user=parsed.username,password=parsed.password,database=parsed.path.lstrip('/'),charset='utf8mb4',cursorclass=DictCursor)
            use_mysql = True
        else:
            c2 = sqlite3.connect(WERSS_DB); c2.row_factory = sqlite3.Row
            use_mysql = False
        ts3 = int((today - timedelta(days=3)).timestamp())
        for mid, mname in WERSSES.items():
            cur = c2.cursor()
            cur.execute("SELECT title, url as link, publish_time FROM articles WHERE mp_id=%s AND publish_time>=%s ORDER BY publish_time DESC LIMIT 5", (mid, ts3))
            rows = cur.fetchall(); cur.close()
            for a in rows:
                ts = int(a["publish_time"])
                d = datetime.fromtimestamp(ts).strftime("%Y-%m-%d")
                werss_raw.append({"title":a["title"],"link":a["link"],"source":mname,"source_type":"werss","date":d,"full_text":"","publish_ts":ts})
        ts8 = int((today - timedelta(days=8)).timestamp())
        for mid, mname in WERSSES.items():
            cur = c2.cursor()
            cur.execute("SELECT title, url as link, publish_time FROM articles WHERE mp_id=%s AND publish_time>=%s AND publish_time<%s AND (title LIKE %s OR title LIKE %s OR title LIKE %s) ORDER BY publish_time DESC LIMIT 3", (mid, ts8, ts3, "%招募%", "%报名%", "%选拔%"))
            rows = cur.fetchall(); cur.close()
            existing = {x["title"] for x in werss_raw if x["source"] == mname}
            for a in rows:
                if a["title"] not in existing:
                    ts = int(a["publish_time"]); d = datetime.fromtimestamp(ts).strftime("%Y-%m-%d")
                    werss_raw.append({"title":a["title"],"link":a["link"],"source":mname,"source_type":"werss","date":d,"full_text":"","publish_ts":ts})
        c2.close()
        print(f"WeRSS: {'MySQL' if use_mysql else 'SQLite'}")
    except Exception as e:
        print(f"WeRSS: {e}")

    all_items.extend(werss_raw)

    # ── 2. Dedupe ──
    deduped = []
    for item in all_items:
        found_at = None
        for idx, ex in enumerate(deduped):
            if is_same_activity(item, ex): found_at = idx; break
        if found_at is not None:
            ex = deduped[found_at]
            if item["source_type"] == "werss" and ex["source_type"] != "werss":
                ex["link"] = item["link"]; ex["cross_origin"] = True; ex["werss_source"] = item["source"]
            continue
        item["cross_origin"] = False; item["werss_source"] = ""
        deduped.append(item)
    print(f"Merge: SDU {sdu_count} + WeRSS {len(werss_raw)} -> {len(deduped)}")

    # ── 3. Filter + Score ──
    red = []; yellow = []; grey = []; werss_only = []
    for item in deduped:
        title = item["title"]; link = item["link"]; src = item["source"]
        sdate = item["date"]; text = item.get("full_text","")[:2000]
        stype = item["source_type"]; is_wx = (stype == "werss")
        if any(kw in title for kw in HARD_SKIP): continue
        if is_wx and any(kw in title for kw in WERSS_HARD_SKIP): continue
        if not any(kw in title for kw in COARSE_KW): continue
        is_red = any(kw in title for kw in RED_KW) and not any(kw in title for kw in RED_BLACKLIST)
        is_lecture = any(kw in title for kw in LECTURE_KW)
        is_past = any(kw in title for kw in DONE_KW)
        is_reported = ("举办" in title or "举行" in title) and not is_red
        is_stale = (src == "控制学院" and sdate < "2026-01-01")
        deadline = extract_deadline(title, text, now_year) if is_red else None
        score, category, tags = score_activity(title, text)
        cross_tag = " [跨源]" if item["cross_origin"] else ""
        out = {"title":title,"link":link,"source":src+cross_tag,"date":sdate,"deadline":deadline,"source_type":stype,"score":score,"category":category,"tags":tags}
        if is_stale: grey.append(out)
        elif is_red:
            if deadline and deadline.date() < today.date():
                out["note"] = f"已截止 {deadline.strftime('%m/%d')}"; grey.append(out)
            else:
                if not deadline:
                    if "青春山" in src: out["note"] = "需校园网登录查看截止日期"
                    elif is_wx: out["note"] = "查看详情获取截止日期"
                red.append(out)
        elif is_lecture:
            if sdate >= today_str: yellow.append(out)
            else: grey.append(out)
        elif is_past or is_reported: grey.append(out)
        else: yellow.append(out)
    shown_titles = {x["title"] for x in red + yellow + grey}
    for item in deduped:
        if item["source_type"] == "werss" and item["title"] not in shown_titles:
            if not any(kw in item["title"] for kw in WERSS_HARD_SKIP): werss_only.append(item)
    red.sort(key=lambda x: -x["score"])
    yellow.sort(key=lambda x: -x["score"])

    # ── 4. Report ──
    lines = [f"## \U0001f4cb 山大活动速览 — {date_str}\\n"]
    if red:
        lines.append("### \U0001f534 需要报名/参与")
        for item in red:
            se = score_emoji(item["score"]); sb = score_bar(item["score"])
            stag = "|".join(item["tags"][:3]) if item["tags"] else ""
            t = item["title"][:48] + "…" if len(item["title"])>48 else item["title"]
            lines.append(f"**{se} [{item['source']}] {t}**")
            lines.append(f"\U0001f3c5 综测相关: {item['score']}/100 {sb}  {stag}")
            meta = f"\U0001f4c5 {item['date']}"
            if item.get("deadline"): meta += f" | ⏰ 截止: {item['deadline'].strftime('%m/%d')}"
            elif item.get("note"): meta += f" | ⚠️ {item['note']}"
            meta += f" | [详情]({item['link']})"
            lines.append(meta)
            if item.get("deadline"):
                rem = (item["deadline"].date() - today.date()).days
                if 0 <= rem <= 3: lines.append(f"⚠️ 仅剩 {rem} 天！")
            lines.append("")
    if yellow:
        lines.append("### \U0001f7e1 讲座/论坛")
        for item in yellow:
            se = score_emoji(item["score"]); sb = score_bar(item["score"])
            t = item["title"][:48] + "…" if len(item["title"])>48 else item["title"]
            lines.append(f"**{se} [{item['source']}] {t}**")
            lines.append(f"\U0001f3c5 综测相关: {item['score']}/100 {sb}")
            lines.append(f"\U0001f4c5 {item['date']} | [详情]({item['link']})\\n")
    if werss_only:
        lines.append("### \U0001f4f0 公众号更新")
        for a in werss_only[:6]:
            t = a["title"][:35] + "…" if len(a["title"])>35 else a["title"]
            ts = a.get("publish_ts",0)
            pub = datetime.fromtimestamp(int(ts)).strftime("%m/%d %H:%M") if ts>1e9 else ""
            lines.append(f"- **{a['source']}** [{t}]({a['link']}) _{pub}_")
    if grey:
        gr = grey[:5]
        lines.append("### ⚪ 资讯速览")
        for item in gr:
            t = item["title"][:40] + "…" if len(item["title"])>40 else item["title"]
            n = item.get("note","")
            lines.append(f"- [{item['source']}] [{t}]({item['link']}) ({item['date']}) {n}")
        if len(grey) > 5: lines.append(f"_...及其他 {len(grey)-5} 条_")
    lines.append("---")
    sp = []
    if red:
        sp.append(f"\U0001f525 **{len(red)} 个报名/比赛机会**")
        for r in sorted(red, key=lambda x:-x["score"])[:3]:
            sp.append(f"{score_emoji(r['score'])} {r['score']}分: {r['title'][:30]}...")
    if yellow: sp.append(f"\U0001f4da {len(yellow)} 场讲座/论坛")
    if werss_only: sp.append(f"\U0001f4f0 {len(werss_only)} 条公众号动态")
    if not red and not yellow: sp.append("\U0001f4ed 今天挺安静，安心学习吧 \U0001f4aa")
    lines.append("\\n".join(sp))
    lines.append("\\n\U0001f4a1 评分说明: 基于山大保研综测加分细则（创新45+劳动25+文艺15+身心15）")
    lines.append(f"\\n_每天 8:30 / 12:30 自动推送 · 明子筛选_")
    markdown = "\\n".join(lines)

    # ── 5. Push via Server酱 ──
    if SERVER_CHAN_KEY:
        try:
            r = requests.post(f"https://sctapi.ftqq.com/{SERVER_CHAN_KEY}.send", data={"title":f"【{date_str} 山大活动】{len(red)}报名 {len(yellow)}讲座","desp":markdown}, timeout=15)
            print(f"Server酱: {'OK' if r.status_code==200 else r.status_code}")
        except Exception as e:
            print(f"Server酱 FAIL: {e}")

    # ── 6. Push via OpenClaw (WeChat) ──
    try:
        import subprocess
        WECHAT_USER = "o9cq805A3CQQP_FhXPE-P26W1wb8@im.wechat"
        result = subprocess.run(
            ["openclaw", "agent", "--agent", "main", "--channel", "openclaw-weixin",
             "--reply-account", "6bf034debfd3-im-bot", "--reply-to", WECHAT_USER,
             "--deliver", "--message", markdown, "--timeout", "60"],
            capture_output=True, text=True, timeout=90
        )
        print(f"OpenClaw微信: {'OK' if result.returncode==0 else 'FAIL'} {result.stderr[:100]}")
    except Exception as e:
        print(f"OpenClaw微信 FAIL: {e}")

    print(f"\\n推送完成: \U0001f534{len(red)} \U0001f7e1{len(yellow)} ⚪{len(grey)} \U0001f4f0{len(werss_only)}\\n")
    print(markdown)
