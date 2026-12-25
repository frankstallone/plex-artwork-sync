"""Static, escaped report with relative local previews only."""
from collections import Counter
from html import escape

from .artwork import ASSETS, KINDS, STATES, label

HEADER = """<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src 'self'; style-src 'unsafe-inline'">
<title>Plex artwork audit</title>
<style>
*{box-sizing:border-box}body{background:#131619;color:#fafafa;font:16px/1.5 system-ui;margin:auto;
max-width:1380px;padding:clamp(16px,4vw,64px)}h1,h2{letter-spacing:-.04em;margin:0;line-height:1.2}
h1{font-size:clamp(34px,5vw,70px)}h2{font-size:34px;margin-top:44px}p,small{color:#b8c2ca}
nav{display:flex;gap:24px}a,b{color:#ffcb65}section{border-top:1px solid #40454a;margin-top:30px}
.grid{display:grid;gap:24px;grid-template-columns:repeat(auto-fill,minmax(min(200px,100%),1fr))}
#backdrop .grid{grid-template-columns:repeat(auto-fill,minmax(min(330px,100%),1fr))}
article{min-width:0;overflow-wrap:anywhere}img{width:100%;object-fit:contain;background:#08090b;
aspect-ratio:2/3;border-radius:6px}#backdrop img{aspect-ratio:16/9}small{display:block}
table{border-collapse:collapse;width:100%;margin:20px 0;font-variant-numeric:tabular-nums}
th,td{text-align:right;padding:7px;border-bottom:1px solid #34393f}th:first-child,td:first-child{text-align:left}
details{margin:18px 0}summary{cursor:pointer;color:#ffcb65}.scroll{overflow:auto}
</style><body><b>PRIVATE &nbsp; / &nbsp; PLEX</b><h1>Artwork audit</h1>
<p>Smallest widths first. Each season counts separately. Inherited art shares the show's source.
Protected posters still appear for review. The previews below are local copies.</p>
<nav><a href="#poster">Posters</a><a href="#backdrop">Backdrops</a><a href="audit.json">Full data</a></nav>"""


def caption(row):
    flags = [key for key in ("inherited", "protected") if row[key]]
    name = escape(label(row))
    info = " · ".join([row["section"], row["kind"], "#" + row["key"], *flags])
    return f"{name}<small>{escape(info)}</small>"


def gallery(report):
    out = [HEADER]
    for asset, (_, ratio) in ASSETS.items():
        rows = [r for r in report["items"] if r["asset"] == asset]
        cutoff = report["thresholds"][asset]
        out.append(f'<section id="{asset}"><h2>{asset.title()}s</h2>'
                   f'<p>Below {cutoff}px wide · Expected {ratio} · {len(rows):,} selections</p>'
                   '<div class="scroll"><table><tr><th>Media</th><th>Low</th><th>Missing</th>'
                   '<th>Unreadable</th><th>At threshold or above</th></tr>')
        for kind in (*KINDS, "total"):
            counts = Counter(r["status"] for r in rows if kind == "total" or r["kind"] == kind)
            cells = "".join(f"<td>{counts[s]:,}</td>" for s in STATES)
            out.append(f"<tr><th>{kind.title()}</th>{cells}</tr>")
        out.append('</table></div><div class="grid">')
        for row in rows:
            name = row["filename"]
            if name:
                out.append(f'<article><a href="{name}"><img src="{name}" loading="lazy" '
                           f'alt="{escape(label(row))}"></a><b>#{row["rank"]:02d} · '
                           f'{row["width"]} × {row["height"]}</b><br>{caption(row)}'
                           f'<small>{name}</small></article>')
        out.append("</div>")
        for status in STATES[:-1]:
            group = [r for r in rows if r["status"] == status]
            out.append(f"<details><summary>{status.title()} ({len(group)})</summary><ol>")
            for row in group:
                prefix = f'{row["width"]} × {row["height"]} · ' if row["width"] else ""
                out.append(f"<li>{prefix}{caption(row)}</li>")
            out.append("</ol></details>")
        out.append("</section>")
    out.append(f'<p>{report["unique_sources"]:,} distinct sources · {report["scan_seconds"]} seconds '
               'to check headers · No changes to Plex</p></body></html>')
    return "\n".join(out)
