import re

def update_ui():
    with open('app/static/index.html', 'r', encoding='utf-8') as f:
        html = f.read()

    # 1. CSS Injection: replace old .tt-rca block with rich AI card styling
    old_css_needle = '.tt-breadcrumbs,.tt-star-icon,.tt-head-arrow,.tt-btn-save{display:none!important}'
    new_css = '''/* ==================== RCA Cards ==================== */
.tt-ai-card{border:1px solid rgba(99,102,241,.28);border-radius:12px;background:var(--card);box-shadow:0 4px 18px rgba(0,0,0,.04);margin:12px 0 16px;overflow:hidden;transition:all .2s ease}
:root[data-theme="dark"] .tt-ai-card{background:var(--panel-2);border-color:rgba(129,140,248,.32);box-shadow:0 6px 24px rgba(0,0,0,.35)}
.tt-ai-card.crit{border-left:4px solid #ef4444}
.tt-ai-card.warn{border-left:4px solid #f59e0b}
.tt-ai-card.watch{border-left:4px solid #3b82f6}
.tt-ai-card-header{padding:12px 18px 10px;background:linear-gradient(to right,rgba(99,102,241,.08),rgba(59,130,246,.04));border-bottom:1px solid var(--line);display:flex;flex-direction:column;gap:6px}
.tt-ai-card-badge-row{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.tt-ai-pill{display:inline-flex;align-items:center;gap:6px;font-size:11px;font-weight:700;padding:2px 10px;border-radius:999px;text-transform:uppercase;letter-spacing:.04em}
.tt-ai-pill.crit{background:rgba(239,68,68,.16);color:#dc2626}
:root[data-theme="dark"] .tt-ai-pill.crit{color:#f87171}
.tt-ai-pill.warn{background:rgba(245,158,11,.16);color:#d97706}
:root[data-theme="dark"] .tt-ai-pill.warn{color:#fbbf24}
.tt-ai-pill.watch{background:rgba(59,130,246,.16);color:#2563eb}
:root[data-theme="dark"] .tt-ai-pill.watch{color:#60a5fa}
.tt-ai-sparkle-tag{background:linear-gradient(135deg,#6366f1,#8b5cf6);color:#fff;font-size:11px;font-weight:700;padding:2px 8px;border-radius:999px;display:inline-flex;align-items:center;gap:4px}
.tt-ai-step-badge{font-size:12px;font-weight:600;color:var(--ink-2)}
.tt-ai-unit-tag{font-size:12px;color:var(--muted);background:var(--panel-3);padding:2px 8px;border-radius:6px;font-weight:500}
.tt-ai-metrics-row{display:flex;align-items:center;gap:10px;flex-wrap:wrap;font-size:12px;color:var(--ink)}
.tt-ai-metric-name{font-size:12.5px;color:var(--ink);font-weight:600}
.tt-ai-stat-pill{background:var(--card);border:1px solid var(--line);padding:2px 8px;border-radius:6px;font-size:11.5px;font-variant-numeric:tabular-nums}
.tt-ai-card-body{padding:14px 18px;display:grid;grid-template-columns:1fr 1fr;gap:14px}
@media (max-width:960px){.tt-ai-card-body{grid-template-columns:1fr}}
.tt-ai-block{border-radius:10px;padding:12px 15px;font-size:12px;line-height:1.55}
.tt-ai-cause-block{background:rgba(99,102,241,.06);border:1px solid rgba(99,102,241,.18);border-left:4px solid #6366f1}
:root[data-theme="dark"] .tt-ai-cause-block{background:rgba(99,102,241,.12);border-color:rgba(129,140,248,.25)}
.tt-ai-rec-block{background:rgba(16,185,129,.06);border:1px solid rgba(16,185,129,.18);border-left:4px solid #10b981}
:root[data-theme="dark"] .tt-ai-rec-block{background:rgba(16,185,129,.12);border-color:rgba(52,211,153,.25)}
.tt-ai-block-title{display:flex;align-items:center;gap:6px;font-size:11.5px;font-weight:700;color:var(--ink);margin-bottom:6px;flex-wrap:wrap}
.tt-ai-block-icon{font-size:14px}
.tt-ai-category-tag{margin-left:auto;font-size:10px;padding:2px 6px;border-radius:4px;background:rgba(99,102,241,.15);color:#4f46e5;font-weight:600}
:root[data-theme="dark"] .tt-ai-category-tag{color:#a5b4fc}
.tt-ai-sop-tag{margin-left:auto;font-size:10px;padding:2px 6px;border-radius:4px;background:rgba(16,185,129,.15);color:#059669;font-weight:600}
:root[data-theme="dark"] .tt-ai-sop-tag{color:#6ee7b7}
.tt-ai-lead{font-size:12.5px;font-weight:700;color:var(--ink);margin:0 0 5px}
.tt-ai-text{margin:0 0 8px;color:var(--ink-2);line-height:1.55}
.tt-ai-impact-bar{background:rgba(245,158,11,.1);border-radius:6px;padding:6px 10px;font-size:11.5px;color:var(--ink);display:flex;align-items:flex-start;gap:6px;line-height:1.45}
.tt-ai-impact-bar b{color:#b45309}
:root[data-theme="dark"] .tt-ai-impact-bar b{color:#fbbf24}
.tt-ai-action-item{display:flex;gap:7px;margin-bottom:6px;align-items:flex-start;line-height:1.5;color:var(--ink-2);font-size:11.5px}
.tt-ai-action-item:last-child{margin-bottom:0}
.tt-ai-action-bullet{color:#10b981;font-size:12px;margin-top:1px}
.tt-ai-card-footer{padding:8px 18px;background:var(--panel-2);border-top:1px solid var(--line);display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px}
.tt-ai-footer-left,.tt-ai-footer-right{display:flex;align-items:center;gap:8px}
.tt-btn-ack{display:inline-flex;align-items:center;gap:6px;padding:5px 12px;border-radius:6px;background:var(--card);border:1px solid var(--line-2);color:var(--ink-2);font-size:11.5px;font-weight:600;cursor:pointer;transition:all .15s}
.tt-btn-ack:hover{background:var(--panel-3);color:var(--ink)}
.tt-btn-ack.acked{background:rgba(34,197,94,.15);border-color:#22c55e;color:#16a34a}
:root[data-theme="dark"] .tt-btn-ack.acked{color:#4ade80}
.tt-btn-copy{display:inline-flex;align-items:center;gap:5px;padding:5px 9px;border-radius:6px;background:transparent;border:1px solid var(--line);color:var(--muted);font-size:11px;cursor:pointer;transition:all .15s}
.tt-btn-copy:hover{color:var(--ink);border-color:var(--line-2)}
.tt-btn-step-jump{font-size:11.5px;font-weight:600;color:#2563eb;text-decoration:none}
.tt-btn-step-jump:hover{text-decoration:underline}

/* Table AI Cause Button & Toolbar */
.tt-table-toolbar{display:flex;justify-content:space-between;align-items:center;padding:8px 12px;background:var(--panel-2);border-bottom:1px solid var(--line);font-size:12px;color:var(--muted)}
.tt-btn-rca{display:inline-flex;align-items:center;gap:4px;padding:3px 8px;border-radius:5px;background:rgba(99,102,241,.12);border:1px solid rgba(99,102,241,.28);color:#4f46e5;font-size:11px;font-weight:600;cursor:pointer;transition:all .15s}
:root[data-theme="dark"] .tt-btn-rca{background:rgba(129,140,248,.18);border-color:rgba(129,140,248,.35);color:#a5b4fc}
.tt-btn-rca:hover{background:#4f46e5;color:#ffffff;border-color:#4f46e5}
.tt-btn-rca.active{background:#4f46e5;color:#ffffff;border-color:#4f46e5}
.tt-btn-expand-all{background:none;border:none;color:#2563eb;font-weight:600;font-size:11.5px;cursor:pointer;padding:2px 6px}
.tt-btn-expand-all:hover{text-decoration:underline}

/* AI Advisor Section Deck */
.tt-advisor-deck{margin-top:28px;background:var(--panel);border:1px solid var(--card-line);border-radius:var(--r-xl);padding:22px 24px;box-shadow:var(--shadow)}
.tt-advisor-header{display:flex;justify-content:space-between;align-items:flex-start;gap:16px;flex-wrap:wrap;padding-bottom:16px;border-bottom:1px solid var(--line);margin-bottom:18px}
.tt-advisor-title-row{display:flex;align-items:center;gap:10px}
.tt-ai-sparkle{font-size:22px;color:#6366f1}
.tt-advisor-titles h3{font-size:17px;font-weight:700;color:var(--ink);margin:0}
.tt-advisor-controls{display:flex;align-items:center;gap:8px}'''

    if old_css_needle in html:
        # replace the old rule and old tt-rca styles
        idx = html.find(old_css_needle)
        end_idx = html.find('.tt-summary-footnote', idx)
        html = html[:idx] + new_css + '\n' + html[end_idx:]
    else:
        # inject into head
        html = html.replace('</style>', new_css + '\n</style>', 1)

    print('CSS successfully updated.')

    with open('app/static/index.html', 'w', encoding='utf-8') as f:
        f.write(html)

if __name__ == '__main__':
    update_ui()
