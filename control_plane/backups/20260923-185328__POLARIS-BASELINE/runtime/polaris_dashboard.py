#!/usr/bin/env python3
from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[2]
CP = ROOT / 'control_plane'
STAGES = [
    ('A', 'Naming task closeout'),
    ('B', 'Governance skeleton'),
    ('C', 'Runtime framework'),
    ('D', 'Research pipeline blueprint'),
    ('E', 'Autonomous class-B build queue'),
]


def read(path: Path) -> str:
    try:
        return path.read_text(encoding='utf-8')
    except FileNotFoundError:
        return ''


def field(text: str, name: str, default: str = 'UNKNOWN') -> str:
    match = re.search(rf'(?mi)^-\s*{re.escape(name)}\s*:\s*(.+?)\s*$', text)
    return match.group(1).strip() if match else default


def markdown_section(text: str, name: str) -> list[str]:
    match = re.search(rf'(?ms)^##\s+{re.escape(name)}\s*\n(.*?)(?=^##\s+|\Z)', text)
    if not match:
        return []
    items = []
    for raw in match.group(1).splitlines():
        item = raw.strip()
        if item.startswith('- '):
            items.append(item[2:].strip())
        elif re.match(r'^\d+\.\s+', item):
            items.append(re.sub(r'^\d+\.\s+', '', item))
    return items


def stage_rows(progress: str) -> list[dict]:
    rows = []
    for stage, default_name in STAGES:
        match = re.search(rf'\|\s*{stage}\s*\|\s*([^|]+)\|\s*([^|]+)\|\s*([^|]+)\|', progress)
        rows.append({
            'stage': stage,
            'name': match.group(1).strip() if match else default_name,
            'status': match.group(2).strip() if match else 'PENDING',
            'notes': match.group(3).strip() if match else 'No status recorded.',
        })
    return rows


def control_plane_files() -> list[dict]:
    files = []
    for path in CP.rglob('*'):
        if path.is_file() and '.git' not in path.parts:
            stat = path.stat()
            files.append({'path': str(path.relative_to(ROOT)), 'mtime': stat.st_mtime, 'size': stat.st_size})
    return files


def recent_files() -> list[dict]:
    return sorted(control_plane_files(), key=lambda item: item['mtime'], reverse=True)[:30]


def recent_stream(window_seconds: int = 10) -> list[dict]:
    now = datetime.now().timestamp()
    stream = []
    for item in control_plane_files():
        age = now - item['mtime']
        if age <= window_seconds:
            stream.append({**item, 'age_seconds': round(age, 1)})
    return sorted(stream, key=lambda item: item['mtime'], reverse=True)


def infer_live_state(files: list[dict], blockers: list[str]) -> tuple[str, float | None]:
    blocker_text = ' '.join(blockers).lower()
    substantive = blocker_text and 'no active blocker' not in blocker_text and '无阻塞' not in blocker_text
    if substantive:
        return 'BLOCKED', None
    if not files:
        return 'IDLE', None
    age = max(0, datetime.now().timestamp() - max(item['mtime'] for item in files))
    if age <= 15:
        return 'ACTIVE', age
    return 'IDLE', age


def outside_changes() -> list[str]:
    try:
        output = subprocess.check_output(
            ['git', 'status', '--porcelain', '--untracked-files=all'],
            cwd=ROOT, text=True, stderr=subprocess.DEVNULL,
        )
    except Exception:
        return ['Git status unavailable']
    paths = []
    for line in output.splitlines():
        for path in (line[3:].split(' -> ') if ' -> ' in line[3:] else [line[3:]]):
            if path and not path.startswith('control_plane/'):
                paths.append(path)
    return paths


def snapshot() -> dict:
    progress = read(CP / 'runtime' / 'POLARIS_PROGRESS.md')
    active = read(CP / 'active' / 'POLARIS-NAMING-REGISTRY.md')
    route = read(CP / 'runtime' / 'routes' / 'POLARIS-NAMING-REGISTRY.route.md')
    intake = read(CP / 'queue' / 'inbox' / '20260923-155805__POLARIS-NAMING-REGISTRY__INBOX.md')
    blockers = markdown_section(progress, 'Blockers')
    files = control_plane_files()
    state, heartbeat_age = infer_live_state(files, blockers)
    return {
        'generated_at': datetime.now(timezone.utc).astimezone().isoformat(timespec='seconds'),
        'scope': field(progress, 'Scope', 'control_plane/ only'),
        'approval_ceiling': field(progress, 'Approval ceiling', 'B'),
        'last_updated': field(progress, 'Last updated', 'Not recorded'),
        'progress_summary': field(progress, 'Progress', 'Unknown'),
        'estimated_completion': field(progress, 'Estimated completion', 'Not recorded'),
        'heartbeat_policy': field(progress, 'Heartbeat policy', 'Not recorded'),
        'live_state': state,
        'heartbeat_age_seconds': heartbeat_age,
        'task': {
            'id': field(active, 'Task ID', 'POLARIS-NAMING-REGISTRY'),
            'status': field(active, 'Status'),
            'approval_class': field(active, 'Approval class'),
            'route_status': field(route, 'Route status'),
            'queue_status': field(intake, 'Status'),
        },
        'stages': stage_rows(progress),
        'recent_actions': markdown_section(progress, 'Recent actions'),
        'next_steps': markdown_section(progress, 'Next steps'),
        'validation': markdown_section(progress, 'Validation'),
        'blockers': blockers,
        'recent_files': sorted(files, key=lambda item: item['mtime'], reverse=True)[:30],
        'recent_stream': recent_stream(10),
        'outside_control_plane_changes': outside_changes(),
        'progress_sha256': hashlib.sha256(progress.encode('utf-8')).hexdigest() if progress else None,
    }


PAGE = r'''<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Polaris 实时控制台</title>
<style>
:root{color-scheme:dark;--bg:#07111f;--panel:#0d1b2d;--line:#24415d;--text:#e8f1fa;--muted:#91a8bd;--green:#56d58d;--amber:#ffc857;--red:#ff7373}*{box-sizing:border-box}body{margin:0;background:linear-gradient(135deg,#07111f,#0a1728);color:var(--text);font:14px -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}.wrap{max-width:1500px;margin:auto;padding:22px}.top{display:flex;justify-content:space-between;gap:16px;align-items:flex-start;margin-bottom:18px}.title h1{margin:0;font-size:28px}.sub,.tiny{color:var(--muted);margin-top:7px}.tiny{font-size:12px}.grid{display:grid;grid-template-columns:repeat(12,1fr);gap:14px}.card{background:rgba(13,27,45,.92);border:1px solid var(--line);border-radius:12px;padding:16px;box-shadow:0 8px 28px #0003}.span4{grid-column:span 4}.span6{grid-column:span 6}.span12{grid-column:span 12}.label{color:var(--muted);font-size:12px;text-transform:uppercase;letter-spacing:.06em}.value{font-size:19px;font-weight:650;margin-top:6px;word-break:break-word}.badge{display:inline-block;border:1px solid var(--line);border-radius:999px;padding:5px 9px;margin:5px 5px 0 0;font-size:12px}.ok,.COMPLETED,.ACTIVE{color:var(--green)}.warn,.IN_PROGRESS,.EXECUTING,.READY,.IDLE{color:var(--amber)}.bad,.BLOCKED{color:var(--red)}table{width:100%;border-collapse:collapse;margin-top:10px}th,td{text-align:left;padding:10px;border-bottom:1px solid var(--line);vertical-align:top}th{color:var(--muted);font-size:12px}.status{font-weight:700}ul,ol{margin:10px 0 0;padding-left:21px}li{margin:7px 0}.files{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:12px}.live{color:var(--green);font-weight:700}.dot{display:inline-block;width:8px;height:8px;border-radius:50%;background:var(--green);box-shadow:0 0 12px var(--green);margin-right:7px}.lamp{display:flex;align-items:center;gap:10px;flex-wrap:wrap}.lamp-pill{display:inline-flex;align-items:center;gap:8px;border:1px solid var(--line);border-radius:999px;padding:8px 12px;font-weight:700}.lamp-on{color:var(--green)}.lamp-off{color:var(--red)}@media(max-width:850px){.span4,.span6{grid-column:span 12}.top{display:block}}
</style></head><body><main class="wrap"><div class="top"><div class="title"><h1>POLARIS 实时控制台</h1><div class="sub">北极星系统 / Polaris System · 只读监控 · 自动刷新 1 秒</div></div><div class="live"><span class="dot"></span>LIVE <span id="clock"></span></div></div><div id="app">加载中…</div></main><script>
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const list=(a,tag='ul')=>`<${tag}>${(a||[]).map(x=>`<li>${esc(x)}</li>`).join('')}</${tag}>`;
const time=f=>new Date(f*1000).toLocaleTimeString();
function render(d){const t=d.task||{},o=d.outside_control_plane_changes||[],stream=d.recent_stream||[],state=d.live_state||'IDLE',cls=state==='ACTIVE'?'ok':state==='BLOCKED'?'bad':'warn',age=d.heartbeat_age_seconds==null?'无可用心跳':`${Math.round(d.heartbeat_age_seconds)} 秒前`;document.getElementById('clock').textContent=d.generated_at||'';document.getElementById('app').innerHTML=`<section class="grid">
<div class="card span12"><div class="label">连接状态</div><div class="lamp"><div class="lamp-pill lamp-on"><span class="dot"></span>连接成功</div><div class="tiny">前端已成功拉取 /api/status，当前时间：${esc(d.generated_at)}</div></div></div>
<div class="card span4"><div class="label">整体进度</div><div class="value">${esc(d.progress_summary)}</div></div>
<div class="card span4"><div class="label">预计完成</div><div class="value">${esc(d.estimated_completion)}</div></div>
<div class="card span4"><div class="label">活跃状态</div><div class="value ${cls}">${esc(state)}</div><div class="sub">最后心跳：${esc(age)}</div><div class="tiny">${esc(d.heartbeat_policy)}</div></div>
<div class="card span4"><div class="label">任务</div><div class="value">${esc(t.id)}</div><span class="badge ${esc(t.status)}">${esc(t.status)}</span><span class="badge">Class ${esc(t.approval_class)}</span></div>
<div class="card span4"><div class="label">边界</div><div class="value">${esc(d.scope)}</div><div class="sub">审批上限：${esc(d.approval_ceiling)}</div></div>
<div class="card span4"><div class="label">最后进度更新</div><div class="value">${esc(d.last_updated)}</div><div class="sub">SHA-256: ${esc((d.progress_sha256||'N/A').slice(0,16))}…</div></div>
<div class="card span12"><div class="label">阶段状态</div><table><thead><tr><th>阶段</th><th>名称</th><th>状态</th><th>说明</th></tr></thead><tbody>${(d.stages||[]).map(s=>`<tr><td>${esc(s.stage)}</td><td>${esc(s.name)}</td><td class="status ${esc(s.status)}">${esc(s.status)}</td><td>${esc(s.notes)}</td></tr>`).join('')}</tbody></table></div>
<div class="card span6"><div class="label">最近动作</div>${list(d.recent_actions)}</div><div class="card span6"><div class="label">下一步</div>${list(d.next_steps,'ol')}</div>
<div class="card span6"><div class="label">验证结果</div>${list(d.validation)}</div><div class="card span6"><div class="label">阻塞原因</div>${list(d.blockers)}</div>
<div class="card span6"><div class="label">最近 10 秒文件变更流</div>${stream.length?`<table><thead><tr><th>时间</th><th>路径</th><th>年龄</th></tr></thead><tbody>${stream.map(f=>`<tr><td>${time(f.mtime)}</td><td class="files">${esc(f.path)}</td><td>${esc(f.age_seconds)}s</td></tr>`).join('')}</tbody></table>`:'<div class="tiny">最近 10 秒内无新文件变更。</div>'}</div>
<div class="card span6"><div class="label">最近 control_plane 文件事件</div><table><thead><tr><th>时间</th><th>路径</th><th>大小</th></tr></thead><tbody>${(d.recent_files||[]).map(f=>`<tr><td>${time(f.mtime)}</td><td class="files">${esc(f.path)}</td><td>${esc(f.size)} B</td></tr>`).join('')}</tbody></table></div>
<div class="card span4"><div class="label">范围哨兵</div><div class="value ${o.length?'warn':'ok'}">control_plane 外现有改动：${o.length}</div><div class="sub">这是工作区当前状态，不代表本看板写入。看板本身仅只读 control_plane/。</div>${o.length?`<details><summary>显示路径</summary><div class="files">${o.map(esc).join('<br>')}</div></details>`:''}<div class="sub">Queue：${esc(t.queue_status)}<br>Route：${esc(t.route_status)}</div></div>
</section>`}
async function tick(){try{const r=await fetch('/api/status',{cache:'no-store'});if(!r.ok)throw new Error('HTTP '+r.status);render(await r.json())}catch(e){const m=e&&e.message?e.message:String(e);document.getElementById('app').innerHTML='<div class="card bad"><div class="label">连接状态</div><div class="value lamp-off">连接失败</div><div class="sub">'+esc(m)+'</div></div>';console.error('dashboard error',e)}}
window.addEventListener('load',tick);setInterval(tick,1000);
</script></body></html>'''


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if urlparse(self.path).path == '/api/status':
            body = json.dumps(snapshot(), ensure_ascii=False).encode('utf-8')
            content_type = 'application/json; charset=utf-8'
        else:
            body = PAGE.encode('utf-8')
            content_type = 'text/html; charset=utf-8'
        self.send_response(200)
        self.send_header('Content-Type', content_type)
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):
        return


def main():
    parser = argparse.ArgumentParser(description='Read-only POLARIS control-plane dashboard')
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--port', type=int, default=8765)
    args = parser.parse_args()
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f'POLARIS dashboard: http://{args.host}:{args.port}', flush=True)
    server.serve_forever()


if __name__ == '__main__':
    main()
