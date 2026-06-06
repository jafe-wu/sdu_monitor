"""企业微信推送"""
import requests


def build_markdown(items):
    from collections import defaultdict
    from datetime import datetime
    today = datetime.now().strftime("%m月%d日")
    lines = [f"## 【{today} 山大新活动】\n"]
    grouped = defaultdict(list)
    for item in items:
        grouped[item["source"]].append(item)
    for source, its in grouped.items():
        lines.append(f"### {source}")
        for item in its:
            extra = ""
            if item.get("time"):
                extra = f" — {item['time']}"
            ai = item.get("ai_summary", "")
            if ai:
                try:
                    import json
                    d = json.loads(ai) if isinstance(ai, str) else ai
                    if d.get("deadline") and d["deadline"] != "未提及":
                        extra += f" | 截止: {d['deadline']}"
                    if d.get("location") and d["location"] != "未提及":
                        extra += f" | {d['location']}"
                except Exception:
                    pass
            lines.append(f"- [{item['title']}]({item['link']}){extra}")
        lines.append("")
    return "\n".join(lines)


def push_to_wechat(webhook_url, items):
    if not webhook_url or not items:
        return False
    payload = {"msgtype": "markdown", "markdown": {"content": build_markdown(items)}}
    try:
        r = requests.post(webhook_url, json=payload, timeout=10)
        return r.status_code == 200
    except Exception as e:
        print(f"WeChat push error: {e}")
        return False


def push_serverchan(sckey, items):
    if not sckey or not items:
        return False
    from datetime import datetime
    title = f"【{datetime.now().strftime('%m月%d日')} 山大新活动】{len(items)} 条"
    try:
        r = requests.post(
            f"https://sctapi.ftqq.com/{sckey}.send",
            data={"title": title, "desp": build_markdown(items)},
            timeout=15,
        )
        return r.status_code == 200
    except Exception as e:
        print(f"ServerChan push error: {e}")
        return False
