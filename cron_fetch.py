import json, os, sys
sys.path.insert(0, '/opt/sdu_monitor')
import database as db
import scraper
import ai_summary
import push
from datetime import datetime

config = json.load(open('/opt/sdu_monitor/config.json', 'r'))
# 密钥优先从环境变量读取
for key in ("llm_api_key", "webhook_url", "server_chan_key"):
    env_val = os.environ.get(f"SDU_{key.upper()}", "")
    if env_val:
        config[key] = env_val
sources = config['sources']
include_kw = config['keywords_include']
exclude_kw = config['keywords_exclude']

print(f'抓取开始: {datetime.now()}')
items = scraper.scrape_all(sources)
new_matched = 0
for item in items:
    if not db.is_new(item['id']):
        continue
    matched = scraper.match_keywords(item['title'], include_kw, exclude_kw)
    item['matched'] = 1 if matched else 0
    item['first_seen'] = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    item['pushed'] = 0
    item['full_text'] = ''
    item['ai_summary'] = ''
    db.upsert_announcement(item)
    if matched:
        new_matched += 1

db.log_fetch(len(items), new_matched)
print(f'完成: {len(items)} 条, 新匹配 {new_matched} 条')

# Optional AI + push (only if configured)
api_key = config.get('llm_api_key', '')
api_base = config.get('llm_api_base', 'https://api.deepseek.com')
model = config.get('llm_model', 'deepseek-chat')

for item in db.get_unpushed():
    src_cfg = next((s for s in sources if s['name'] == item['source']), None)
    src_type = src_cfg['type'] if src_cfg else 'unknown'
    if not item.get('full_text'):
        full_text = scraper.fetch_detail(item['link'], src_type)
        db.update_full_text(item['id'], full_text)
        item['full_text'] = full_text
    if api_key and not item.get('ai_summary') and item.get('full_text'):
        summary = ai_summary.summarize(api_key, api_base, model, item['title'], item['full_text'])
        if summary:
            db.update_ai_summary(item['id'], json.dumps(summary, ensure_ascii=False))
            item['ai_summary'] = json.dumps(summary, ensure_ascii=False)

webhook = config.get('webhook_url', '')
unpushed = db.get_unpushed()
if webhook and unpushed:
    if push.push_to_wechat(webhook, unpushed):
        for it in unpushed:
            db.mark_pushed(it['id'])
        print(f'推送成功: {len(unpushed)} 条')

print('Done.')
