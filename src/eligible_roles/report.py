"""The shortlist as one self-contained page, opened from disk."""

from __future__ import annotations

import shlex
from datetime import date
from html import escape
from urllib.parse import urlsplit

from .models import Outcome, Reason
from .pipeline import Result, Row

_WORD = {Outcome.PASS: "Can apply", Outcome.ASK: "Ask first", Outcome.BLOCK: "Ruled out"}

_CSS = """
:root{--bg:#fbfaf7;--ink:#1c1b19;--soft:#5c5850;--line:#dedad0;--card:#fff;--go:#0b5d3b;--go-bg:#e2f2ea;
--ask:#7a4300;--ask-bg:#fbeed7;--no:#8c1d18;--no-bg:#fbe6e4;--link:#0b4f8a}
@media(prefers-color-scheme:dark){:root{--bg:#171614;--ink:#f1eee6;--soft:#b5afa2;--line:#38352f;
--card:#201f1c;--go:#8fdcb6;--go-bg:#12382a;--ask:#f5c98a;--ask-bg:#40290c;--no:#f5aaa4;--no-bg:#45191a;
--link:#8fc4f5}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);
font:16px/1.5 ui-sans-serif,system-ui,-apple-system,"Segoe UI",sans-serif}
main{max-width:56rem;margin:0 auto;padding:2rem 1rem 4rem}h1{font-size:1.75rem;line-height:1.2;margin:0}
h2{font-size:1.25rem;margin:2.5rem 0 .75rem}h3{font-size:1.05rem;margin:0}.soft{color:var(--soft)}
a{color:var(--link)}:focus-visible{outline:3px solid var(--link);outline-offset:2px;border-radius:2px}
form{display:flex;flex-wrap:wrap;gap:1rem;align-items:end;margin:1.5rem 0}label{display:block;font-size:.9rem}
input,select{font:inherit;color:inherit;background:var(--card);border:1px solid var(--soft);
border-radius:6px;padding:.5rem .6rem;min-height:44px}input{width:16rem;max-width:100%}
ol{list-style:none;padding:0;margin:0}.role{background:var(--card);border:1px solid var(--line);
border-radius:10px;padding:1rem 1.1rem;margin:0 0 .75rem}.role p{margin:.35rem 0}
.tag{display:inline-block;font-size:.85rem;font-weight:600;border-radius:4px;padding:.1rem .5rem}
.pass{color:var(--go);background:var(--go-bg)}.ask{color:var(--ask);background:var(--ask-bg)}
.block{color:var(--no);background:var(--no-bg)}summary{cursor:pointer;min-height:28px;color:var(--link)}
.why{margin:.5rem 0 0;padding:0 0 0 1.1rem}.why li{margin:.4rem 0}q{color:var(--soft)}
code{font-size:.85em;overflow-wrap:anywhere}table{border-collapse:collapse}td,th{text-align:left;
padding:.35rem 1rem .35rem 0;border-bottom:1px solid var(--line)}td:last-child{font-variant-numeric:tabular-nums}
[hidden]{display:none}
"""

_JS = """
const q=document.getElementById('q'),v=document.getElementById('v'),n=document.getElementById('n');
const roles=[...document.querySelectorAll('#roles>.role')];
function show(){const t=q.value.trim().toLowerCase();let c=0;for(const r of roles){
const ok=(!t||r.textContent.toLowerCase().includes(t))&&(!v.value||r.dataset.v===v.value);
r.hidden=!ok;c+=ok}n.textContent=c+' of '+roles.length+' roles shown'}
q.addEventListener('input',show);v.addEventListener('change',show);
document.querySelector('form').addEventListener('submit',e=>e.preventDefault());show();
"""


def _reason(r: Reason) -> str:
    quote = f" <q>{escape(r.quote)}</q>" if r.quote else ""
    return (
        f'<li><span class="tag {r.outcome}">{_WORD[r.outcome]}</span> '
        f"{escape(r.rule.capitalize())}: {escape(r.detail)}.{quote}</li>"
    )


def _link(url: str, label: str) -> str:
    # Posting URLs come from outside, so only web links become links.
    if urlsplit(url).scheme not in ("http", "https"):
        return escape(label)
    return f'<a href="{escape(url, quote=True)}" rel="noopener noreferrer">{escape(label)}</a>'


def _role(row: Row, status: str) -> str:
    p, d = row.posting, row.decision
    posted = f", posted {p.posted:%d %b %Y}" if p.posted else ""
    deadline = f", <strong>closes {p.deadline:%d %b %Y}</strong>" if p.deadline else ""
    asks = [r for r in d.reasons if r.outcome is Outcome.ASK]
    lines = [
        f"<h3>{_link(p.url, p.title)}</h3>",
        f"<p>{escape(p.company)} · {escape('; '.join(p.locations) or 'Place not given')}"
        f'<span class="soft">{posted}{deadline}</span></p>',
        f'<p><span class="tag {d.outcome}">{_WORD[d.outcome]}</span> '
        + escape("; ".join(r.detail for r in asks))
        + "</p>",
    ]
    if row.match:
        lines.append(f"<p>{escape(row.match.work)}</p><p>{escape(row.match.summary)}.</p>")
    elif not row.read_twice:
        lines.append("<p class=soft>Read once, not compared with your facts yet.</p>")
    if status:
        lines.append(f"<p><strong>Your status:</strong> {escape(status)}</p>")
    why = "".join(_reason(r) for r in d.reasons)
    if row.match:
        why += "".join(
            f"<li>{r.status.capitalize()} ({'must have' if r.must_have else 'nice to have'}): "
            f"<q>{escape(r.quote)}</q></li>"
            for r in row.match.requirements
        )
    lines.append(
        f"<details><summary>Why</summary><ul class=why>{why}</ul>"
        f"<p class=soft>Packet: <code>eligible packet {escape(shlex.quote(p.uid))}</code></p></details>"
    )
    return f'<li class="role" data-v="{d.outcome}">{"".join(lines)}</li>'


def page(result: Result, status: dict[str, str], today: date) -> str:
    can = sum(r.decision.outcome is Outcome.PASS for r in result.rows)
    ask = len(result.rows) - can
    read = len(result.rows) + len(result.blocked)
    why = "".join(f"<tr><td>{escape(k)}</td><td>{n}</td></tr>" for k, n in result.why_blocked())
    roles = "".join(_role(r, status.get(r.posting.uid, "")) for r in result.rows)
    blocked = "".join(
        f"<li class=role><h3>{_link(r.posting.url, r.posting.title)}</h3>"
        f"<p>{escape(r.posting.company)}</p><ul class=why>"
        + "".join(_reason(x) for x in r.decision.of(Outcome.BLOCK))
        + "</ul></li>"
        for r in result.blocked
    )
    unread = (
        f"<p>{len(result.unread)} postings could not be read and are not judged.</p>"
        if result.unread
        else ""
    )
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Can I apply?</title>
<style>{_CSS}</style></head><body><main><h1>Can I apply?</h1>
<p>{today:%d %B %Y}. {read} postings read: you can apply to {can}, {ask} need a question answered
first, {len(result.blocked)} are ruled out.</p>{unread}
<form role="search"><div><label for="q">Search</label><input id="q" type="search"></div>
<div><label for="v">Show</label><select id="v"><option value="">All</option>
<option value="pass">Can apply</option><option value="ask">Ask first</option></select></div></form>
<p id="n" role="status" class="soft"></p><ol id="roles">{roles}</ol>
<h2>What rules you out</h2><p class="soft">A posting can fail more than one rule.</p>
<table><thead><tr><th scope="col">Rule</th><th scope="col">Postings</th></tr></thead>
<tbody>{why}</tbody></table>
<details><summary>See all {len(result.blocked)} with the sentence that rules each one out</summary>
<ol>{blocked}</ol></details></main><script>{_JS}</script></body></html>
"""
