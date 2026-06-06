"""AI 提取活动关键信息"""
import json
import requests
import time


def summarize(api_key, api_base, model, title, full_text):
    """
    用 LLM 从活动正文中提取结构化信息。
    返回 dict: {deadline, time, location, eligibility, signup, summary}
    """
    if not api_key or not full_text:
        return {}

    prompt = f"""请从以下山东大学活动通知中提取关键信息，返回严格 JSON：

{{
  "deadline": "报名截止日期，如无则填'未提及'",
  "time": "活动举办时间，如无则填'未提及'",
  "location": "活动地点，如无则填'未提及'",
  "eligibility": "参与对象/条件，如无则填'未提及'",
  "signup": "报名方式/链接，如无则填'未提及'",
  "summary": "一句话概括活动内容（30字以内）"
}}

活动标题：{title}

活动正文（截取）：
{full_text[:2500]}
"""

    for attempt in range(3):
        try:
            r = requests.post(
                f"{api_base}/chat/completions",
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": model,
                    "messages": [{"role": "user", "content": prompt}],
                    "temperature": 0.3,
                    "max_tokens": 400,
                    "response_format": {"type": "json_object"},
                },
                timeout=30,
            )
            if r.status_code == 200:
                content = r.json()["choices"][0]["message"]["content"]
                return json.loads(content)
            elif r.status_code == 429:
                wait = 5 * (attempt + 1)
                print(f"  AI 限流 429, 等待 {wait}s 后重试 ({attempt+1}/3)")
                time.sleep(wait)
                continue
            else:
                print(f"  AI API error: {r.status_code} {r.text[:200]}")
                return {}
        except Exception as e:
            if attempt < 2:
                print(f"  AI 请求失败, 重试 ({attempt+1}/3): {e}")
                time.sleep(3)
                continue
            print(f"  AI request failed: {e}")
            return {}
    return {}


def format_summary(data):
    """将 AI 摘要 dict 格式化为展示文本"""
    if not data:
        return ""
    parts = []
    if data.get("deadline") and data["deadline"] != "未提及":
        parts.append(f"⏰ 截止: {data['deadline']}")
    if data.get("time") and data["time"] != "未提及":
        parts.append(f"📅 时间: {data['time']}")
    if data.get("location") and data["location"] != "未提及":
        parts.append(f"📍 地点: {data['location']}")
    if data.get("eligibility") and data["eligibility"] != "未提及":
        parts.append(f"👤 对象: {data['eligibility']}")
    if data.get("signup") and data["signup"] != "未提及":
        parts.append(f"📝 报名: {data['signup']}")
    if data.get("summary"):
        parts.append(f"💡 {data['summary']}")
    return "\n".join(parts)
