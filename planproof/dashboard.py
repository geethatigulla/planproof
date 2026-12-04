"""One self-contained HTML page of results: python -m planproof dashboard --out out/run200

Reads the task set, every cached eval and the verifier self-test, and writes
`<out>/dashboard.html` (inline SVG charts, embedded thumbnails, no network).
"""
from __future__ import annotations

import base64
import html
import io
import json
from pathlib import Path

from PIL import Image

from .evaluate import load_tasks
from .grading import score
from .report import build_report

# Reference categorical slots 1-3 (validated all-pairs in both modes) + text/surface tokens.
CSS = """
.viz-root{color-scheme:light;--surface-0:#f4f3ef;--surface-1:#fcfcfb;--border:#dedcd5;--grid:#e9e7e1;
--text-primary:#0b0b0b;--text-secondary:#52514e;--text-muted:#7a7974;
--series-1:#2a78d6;--series-2:#eb6834;--series-3:#1baf7a;--good:#008300;--critical:#d03b3b}
@media (prefers-color-scheme:dark){:root:where(:not([data-theme="light"])) .viz-root{color-scheme:dark;
--surface-0:#111110;--surface-1:#1a1a19;--border:#34332f;--grid:#2a2926;--text-primary:#f0efec;
--text-secondary:#c3c2b7;--text-muted:#8e8d86;--series-1:#3987e5;--series-2:#d95926;--series-3:#199e70;
--good:#0ca30c;--critical:#e66767}}
*{box-sizing:border-box}
body{margin:0;background:var(--surface-0);color:var(--text-primary);
font:15px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
.viz-root{background:var(--surface-0)}
main{max-width:1080px;margin:0 auto;padding:32px 20px 64px}
h1{font-size:28px;margin:0 0 4px}h2{font-size:19px;margin:0 0 4px}
.sub{color:var(--text-secondary);margin:0 0 20px}
.card{background:var(--surface-1);border:1px solid var(--border);border-radius:10px;padding:20px;margin:0 0 18px}
.lede{color:var(--text-secondary);margin:0 0 14px;max-width:760px}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px;margin:0 0 18px}
.tile{background:var(--surface-1);border:1px solid var(--border);border-radius:10px;padding:14px 16px}
.tile .v{font-size:30px;font-weight:650;letter-spacing:-.01em;font-variant-numeric:tabular-nums}
.tile .k{color:var(--text-secondary);font-size:13px}
.grid2{display:grid;grid-template-columns:repeat(auto-fit,minmax(320px,1fr));gap:18px}
.legend{display:flex;gap:16px;flex-wrap:wrap;font-size:13px;color:var(--text-secondary);margin:0 0 8px}
.legend i{display:inline-block;width:10px;height:10px;border-radius:2px;margin-right:6px;vertical-align:-1px}
svg text{fill:var(--text-secondary);font-size:12px;font-family:inherit}
svg .lbl{fill:var(--text-primary)}svg .val{fill:var(--text-primary);font-variant-numeric:tabular-nums}
.hit{fill:transparent;cursor:default}
#tip{position:fixed;pointer-events:none;background:var(--surface-1);color:var(--text-primary);
border:1px solid var(--border);border-radius:6px;padding:6px 9px;font-size:12px;box-shadow:0 4px 14px #0002;
display:none;max-width:280px;z-index:9}
table{border-collapse:collapse;width:100%;font-size:13px;font-variant-numeric:tabular-nums}
th,td{text-align:left;padding:6px 8px;border-bottom:1px solid var(--grid)}
th{color:var(--text-secondary);font-weight:600}td.n{text-align:right}th.n{text-align:right}
.ok{color:var(--good);font-weight:600}.bad{color:var(--critical);font-weight:600}
.gallery{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:16px}
.gallery figure{margin:0;background:var(--surface-1);border:1px solid var(--border);border-radius:10px;overflow:hidden}
.gallery img{width:100%;display:block;background:#fff}
.gallery figcaption{padding:10px 12px;font-size:13px;color:var(--text-secondary)}
.gallery b{color:var(--text-primary)}
details{margin-top:10px}summary{cursor:pointer;color:var(--text-secondary);font-size:13px}
code{font-size:12px}
"""

JS = """
const tip=document.getElementById('tip');
document.querySelectorAll('[data-tip]').forEach(el=>{
 el.addEventListener('mousemove',e=>{tip.innerHTML=el.dataset.tip;tip.style.display='block';
  const x=Math.min(e.clientX+14,innerWidth-tip.offsetWidth-8);tip.style.left=x+'px';tip.style.top=(e.clientY+14)+'px'});
 el.addEventListener('mouseleave',()=>tip.style.display='none');});
"""

MUTATION_LABEL = {
    "drop_door": "Remove a door", "extra_door": "Add a door", "move_door": "Move a door to another wall",
    "shift_wall_0.5m": "Shift a wall by 0.5 m", "remove_wall": "Remove a wall",
    "swap_labels (no OCR)": "Swap two room labels",
}

FAMILY_LABEL = {
    "room_count": "Count rooms", "total_doors": "Count all doors", "doors_of_room": "Doors of one room",
    "connected_rooms": "Rooms next door", "room_area": "Area of a room", "extreme_room": "Largest / smallest",
    "door_path": "Doors on shortest walk", "direction": "Compass direction", "entrance_room": "Find the entrance",
    "area_audit": "Check printed total",
}


def _e(s) -> str:
    return html.escape(str(s), quote=True)


def _bar(x, y, w, h, r=4):
    """Horizontal bar, square at the baseline, 4px rounded data end."""
    if w <= 0:
        return ""
    r = min(r, w, h / 2)
    return (f"M{x:.1f},{y:.1f}h{w - r:.1f}a{r},{r} 0 0 1 {r},{r}v{h - 2 * r:.1f}"
            f"a{r},{r} 0 0 1 {-r},{r}h{-(w - r):.1f}z")


def _vbar(x, base, w, h, r=4):
    """Vertical bar rising from `base`, rounded top."""
    if h <= 0:
        return ""
    r = min(r, h, w / 2)
    return (f"M{x:.1f},{base:.1f}v{-(h - r):.1f}a{r},{r} 0 0 1 {r},{-r}h{w - 2 * r:.1f}"
            f"a{r},{r} 0 0 1 {r},{r}v{h - r:.1f}z")


def grouped_hbars(rows, series, width=640):
    """rows: [(label, [acc|None per series], [n per series])]; series: [(name, css var)]."""
    left, right, bh, gap, rgap = 168, 44, 9, 2, 14
    k = len(series)
    rh = k * bh + (k - 1) * gap
    height = len(rows) * (rh + rgap) + 24
    pw = width - left - right
    out = [f'<svg viewBox="0 0 {width} {height}" width="100%" role="img" aria-label="Accuracy by question type">']
    for t in (0, 25, 50, 75, 100):
        x = left + pw * t / 100
        out.append(f'<line x1="{x:.1f}" x2="{x:.1f}" y1="0" y2="{height - 20}" stroke="var(--grid)"/>'
                   f'<text x="{x:.1f}" y="{height - 6}" text-anchor="middle">{t}%</text>')
    for i, (label, vals, ns) in enumerate(rows):
        y0 = i * (rh + rgap) + 4
        out.append(f'<text class="lbl" x="{left - 10}" y="{y0 + rh / 2 + 4:.1f}" text-anchor="end">{_e(label)}</text>')
        for j, ((name, var), v, n) in enumerate(zip(series, vals, ns)):
            if v is None:
                continue
            y = y0 + j * (bh + gap)
            w = pw * v
            tip = f"<b>{_e(label)}</b><br>{_e(name)}: {100 * v:.0f}% of {n} questions"
            if len(series) == 1:
                tip = f"<b>{_e(label)}</b><br>{100 * v:.0f}% {_e(name)} of {n} questions"
            out.append(f'<path d="{_bar(left, y, w, bh)}" fill="var({var})"/>')
            if j == 0:
                out.append(f'<text class="val" x="{left + w + 6:.1f}" y="{y + bh - 1:.1f}">{100 * v:.0f}%</text>')
            out.append(f'<rect class="hit" x="{left}" y="{y - 1}" width="{pw}" height="{bh + 2}" data-tip="{_e(tip)}"/>')
    out.append(f'<line x1="{left}" x2="{left}" y1="0" y2="{height - 20}" stroke="var(--text-muted)"/></svg>')
    return "".join(out)


def vbars(title, items, width=320, height=190, note="", what="correct"):
    """items: [(label, acc|None, n)] single series."""
    top, bottom, left, right = 22, 40, 36, 8
    ph = height - top - bottom
    k = len(items)
    slot = (width - left - right) / max(k, 1)
    bw = min(44, slot * 0.55)
    out = [f'<div><h3 style="font-size:14px;margin:0 0 2px">{_e(title)}</h3>'
           f'<p class="lede" style="font-size:12px;margin:0 0 4px">{_e(note)}</p>'
           f'<svg viewBox="0 0 {width} {height}" width="100%" role="img" aria-label="{_e(title)}">']
    base = top + ph
    for t in (50, 100):
        y = base - ph * t / 100
        out.append(f'<line x1="{left}" x2="{width - right}" y1="{y:.1f}" y2="{y:.1f}" stroke="var(--grid)"/>'
                   f'<text x="{left - 6}" y="{y + 4:.1f}" text-anchor="end">{t}%</text>')
    for i, (label, v, n) in enumerate(items):
        cx = left + slot * (i + 0.5)
        if v is not None:
            h = ph * v
            out.append(f'<path d="{_vbar(cx - bw / 2, base, bw, h)}" fill="var(--series-1)"/>'
                       f'<text class="val" x="{cx:.1f}" y="{base - h - 5:.1f}" text-anchor="middle">{100 * v:.0f}%</text>')
            tip = f"<b>{_e(title)}: {_e(label)}</b><br>{100 * v:.0f}% {what} of {n} questions"
            out.append(f'<rect class="hit" x="{cx - slot / 2:.1f}" y="{top}" width="{slot:.1f}" height="{ph}" data-tip="{_e(tip)}"/>')
        out.append(f'<text class="lbl" x="{cx:.1f}" y="{base + 16}" text-anchor="middle">{_e(label)}</text>'
                   f'<text x="{cx:.1f}" y="{base + 31}" text-anchor="middle">n={n}</text>')
    out.append(f'<text x="{left - 6}" y="{base + 4}" text-anchor="end">0%</text>'
               f'<line x1="{left}" x2="{width - right}" y1="{base}" y2="{base}" stroke="var(--text-muted)"/></svg></div>')
    return "".join(out)


def _thumb(path: Path, width=560) -> str:
    im = Image.open(path).convert("RGB")
    im = im.resize((width, round(im.height * width / im.width)), Image.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=82)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


def _merge(acc_rows):
    n = sum(r["n"] for r in acc_rows if r)
    if not n:
        return None, 0
    return sum(r["acc"] * r["n"] for r in acc_rows if r) / n, n


def _pick_main(models):
    """The image-model eval with the most answers is the headline model."""
    img = [(m["overall"]["n"], t) for t, m in models.items() if not m["blind"] and not t.startswith("prior")]
    return max(img)[1] if img else None


def _gallery(run_dir, tasks, tag, limit=4):
    """Wrong answers that illustrate the headline findings."""
    resp = {}
    for line in (run_dir / "evals" / tag / "responses.jsonl").read_text(encoding="utf-8").splitlines():
        r = json.loads(line)
        if r.get("error") is None:
            resp[r["id"]] = r["reply"]
    wants = [
        ("direction", lambda t: t["knobs"]["compass_rot"] != 0, "North arrow turned - the model answered as if north were up."),
        ("room_area", lambda t: not t["knobs"]["show_dims"], "No dimensions printed - the model had to use the scale bar."),
        ("total_doors", lambda t: True, "Counting every door in a busy plan."),
        ("connected_rooms", lambda t: True, "Following doors from one room to its neighbours."),
        ("area_audit", lambda t: True, "Checking a printed total against the drawing."),
    ]
    cards = []
    for fam, cond, why in wants:
        for tid, reply in resp.items():
            t = tasks.get(tid)
            if not t or t["family"] != fam or not cond(t):
                continue
            s = score(t, reply)
            if s["correct"] or s["parsed"] in (None, []):
                continue
            gold = ", ".join(t["answer"]) if isinstance(t["answer"], list) else t["answer"]
            got = ", ".join(s["parsed"]) if isinstance(s["parsed"], list) else s["parsed"]
            cards.append(f'<figure><img alt="Floor plan {_e(t["plan_id"])}" loading="lazy" '
                         f'src="{_thumb(run_dir / t["image"])}"><figcaption>{_e(why)}<br>'
                         f'<b>Q:</b> {_e(t["question"])}<br><b>Verified answer:</b> {_e(gold)} &nbsp; '
                         f'<b>Model:</b> <span class="bad">{_e(got)}</span> &nbsp; <code>{_e(tid)}</code>'
                         f'</figcaption></figure>')
            break
        if len(cards) >= limit:
            break
    return "".join(cards)


EDIT_LABEL = {"orig": "as drawn", "rot90": "turned 90°", "rot180": "upside down", "rot270": "turned 270°",
              "pad": "white border", "shrink": "shrunk 75%", "jpeg": "JPEG q30", "north_up": "turned north-up"}


def _pair_card(set_dir, tasks, row):
    """Two versions of one image whose answers disagree."""
    g = row["group"]
    edit = row["flips"][0]
    figs = []
    for e in ("orig", edit):
        t = tasks.get(f"{g}__{e}")
        if t:
            figs.append(f'<div><img alt="{_e(EDIT_LABEL.get(e, e))}" loading="lazy" src="{_thumb(set_dir / t["image"], 420)}">'
                        f'<p style="margin:4px 0 0;font-size:13px"><b>{_e(EDIT_LABEL.get(e, e))}:</b> '
                        f'model says <span class="bad">{_e(row["answers"][e])}</span></p></div>')
    t0 = tasks.get(f"{g}__orig", {})
    gold = t0.get("answer")
    key = f' &nbsp; Verified answer: <b>{_e(gold)}</b>' if gold is not None else ""
    return (f'<figure style="padding:12px"><div style="display:grid;grid-template-columns:1fr 1fr;gap:10px">'
            f'{"".join(figs)}</div><figcaption style="padding:8px 0 0"><b>Q:</b> {_e(t0.get("question", ""))}{key}'
            f'</figcaption></figure>')


EDIT_ORDER = ["orig", "rot90", "rot180", "rot270", "pad", "shrink", "jpeg", "north_up"]


def hbars1(title, items, note="", what="correct"):
    """Single-series horizontal bars: items [(label, value 0-1 | None, n)]."""
    rows = [(lab, [v], [n]) for lab, v, n in items]
    svg = grouped_hbars(rows, [(what, "--series-1")], width=480)
    return (f'<div><h3 style="font-size:14px;margin:0 0 2px">{_e(title)}</h3>'
            f'<p class="lede" style="font-size:12px;margin:0 0 4px">{_e(note)}</p>{svg}</div>')


def consistency_section(set_dir, heading=None) -> str:
    """Dashboard card for a label-free (metamorphic) set."""
    set_dir = Path(set_dir)
    rep = build_report(set_dir)
    cands = [(m["consistency"]["judged"], t) for t, m in rep["models"].items()
             if m.get("consistency") and not m["blind"] and not t.startswith("prior")]
    if not cands:
        return ""
    tag = max(cands)[1]
    m = rep["models"][tag]
    c = m["consistency"]
    tasks = {t["id"]: t for t in load_tasks(set_dir)}
    pw = c["provably_wrong"]
    parts = [f'<section class="card"><h2>{_e(heading or "Label-free check")}</h2>'
             f'<p class="lede">The same question on edited copies of the same image. Turning the whole sheet '
             f'(the north arrow turns with it), adding a border or saving as JPEG cannot change the true answer, '
             f'so if the model\'s answer changes it is <b>provably wrong</b>, with no answer key. '
             f'Model: <code>{_e(tag)}</code>.</p>'
             f'<div class="tiles"><div class="tile"><div class="v">{pw}/{c["judged"]}</div>'
             f'<div class="k">questions where the answer changed ({100 * pw / max(c["judged"], 1):.0f}%)</div></div>']
    v = c.get("validation")
    if v:
        parts.append(f'<div class="tile"><div class="v">{v["caught_without_key"]}/{v["groups_with_a_real_error"]}</div>'
                     f'<div class="k">real errors caught without the answer key</div></div>'
                     f'<div class="tile"><div class="v">{v["false_alarms"]}</div>'
                     f'<div class="k">false alarms (flagged but every version right)</div></div>')
    parts.append("</div>")
    order = lambda kv: EDIT_ORDER.index(kv[0]) if kv[0] in EDIT_ORDER else 99
    charts = [hbars1("How often the answer changed",
                     [(EDIT_LABEL.get(e, e), d["flipped"] / d["n"] if d["n"] else None, d["n"])
                      for e, d in sorted(c["flip_rate_by_transform"].items(), key=order)],
                     note="Share of questions whose answer differs from the original image.", what="answer changed")]
    if v:
        acc = v["accuracy_by_transform"]
        charts.append(hbars1("Accuracy on each version", [(EDIT_LABEL.get(e, e), d["right"] / d["n"] if d["n"] else None,
                                                           d["n"]) for e, d in sorted(acc.items(), key=order)],
                             note="Answer key known (PlanProof plans)."))
    nu = c.get("north_up_test")
    if nu:
        charts.append(vbars("Turn the sheet north-up", [("arrow turned", nu["right_as_drawn"] / nu["n"], nu["n"]),
                                                        ("sheet turned north-up", nu["right_after_turning_north_up"] / nu["n"], nu["n"])],
                            note="Same plans, same questions; only the page is turned so the arrow points up."))
    ta = c.get("turn_away_test")
    if ta:
        charts.append(vbars("Turn a north-up sheet away", [("north up", ta["right_north_up"] / ta["n"], ta["n"]),
                                                           ("turned 90°", ta["right_after_turning_90"] / ta["n"], ta["n"])],
                            note="Direction questions on plans drawn north-up, then turned."))
    parts.append(f'<div class="grid2">{"".join(charts)}</div>')
    bad = [r for r in m["consistency_rows"] if r["status"] == "provably_wrong"]
    if bad:
        parts.append(f'<h3 style="font-size:15px;margin:18px 0 8px">Caught without an answer key</h3>'
                     f'<div class="gallery">{"".join(_pair_card(set_dir, tasks, r) for r in bad[:2])}</div>')
    parts.append("</section>")
    return "".join(parts)


def build_dashboard(run_dir, extra=()) -> Path:
    run_dir = Path(run_dir)
    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    rep = build_report(run_dir)
    models = rep["models"]
    tasks = {t["id"]: t for t in load_tasks(run_dir)}
    main_tag = _pick_main(models)
    blind_tag = f"{main_tag}-blind" if main_tag and f"{main_tag}-blind" in models else None
    prior_tag = next((t for t in models if t.startswith("prior")), None)

    selftest = None
    for p in (run_dir / "selftest.json", run_dir.parent / "selftest.json"):
        if p.exists():
            selftest = json.loads(p.read_text(encoding="utf-8"))
            break

    def overall(tag):
        return models[tag]["overall"] if tag else None

    c = manifest["counts"]
    tiles = [(f"{c['tasks']}", "verified questions"),
             (f"{c['images']}", f"floor plan images ({c['plans_accepted']} plans + twins)" if "plans_accepted" in c
              else "images (original + edited copies)")]
    if selftest:
        struct = [v for k, v in selftest["mutations"].items() if "label" not in k]
        caught = sum(v.get("caught", 0) for v in struct)
        tried = caught + sum(v.get("missed", 0) for v in struct)
        tiles.append((f"{100 * caught / tried:.0f}%", f"broken drawings caught ({caught}/{tried})"))
    if main_tag:
        tiles.append((f"{100 * overall(main_tag)['acc']:.0f}%", f"{main_tag.replace('gemini-gemini-', 'gemini-')} with the picture"))
    if blind_tag:
        tiles.append((f"{100 * overall(blind_tag)['acc']:.0f}%", "same model, picture removed"))
    if prior_tag:
        tiles.append((f"{100 * overall(prior_tag)['acc']:.0f}%", "always guess the most common answer"))
    tiles_html = "".join(f'<div class="tile"><div class="v">{_e(v)}</div><div class="k">{_e(k)}</div></div>'
                         for v, k in tiles)

    sections = []
    if main_tag:
        series = [("With the picture", "--series-1", main_tag)]
        if blind_tag:
            series.append(("Picture removed", "--series-2", blind_tag))
        if prior_tag:
            series.append(("Most common answer", "--series-3", prior_tag))
        mf = models[main_tag]["by_family"]
        fams = sorted(mf, key=lambda f: -mf[f]["acc"])
        rows = []
        for f in fams:
            vals, ns = [], []
            for _, _, tag in series:
                a = models[tag]["by_family"].get(f)
                vals.append(a["acc"] if a else None)
                ns.append(a["n"] if a else 0)
            rows.append((FAMILY_LABEL.get(f, f), vals, ns))
        legend = "".join(f'<span><i style="background:var({v})"></i>{_e(n)}</span>' for n, v, _ in series)
        table = "".join(f"<tr><td>{_e(r[0])}</td>" + "".join(
            f'<td class="n">{"-" if v is None else f"{100 * v:.0f}% (n={n})"}</td>' for v, n in zip(r[1], r[2]))
            + "</tr>" for r in rows)
        sections.append(
            f'<section class="card"><h2>Which questions does the model get right?</h2>'
            f'<p class="lede">Every answer is checked by rules against the verified truth, with no AI judge. '
            f'Removing the picture shows whether the model really reads the drawing.</p>'
            f'<div class="legend">{legend}</div>{grouped_hbars(rows, [(n, v) for n, v, _ in series])}'
            f'<details><summary>Table view</summary><table><tr><th>Question type</th>'
            + "".join(f'<th class="n">{_e(n)}</th>' for n, _, _ in series) + f"</tr>{table}</table></details></section>")

        cv = models[main_tag]["curves"]
        rooms = cv["n_rooms"]
    if main_tag and rooms:
        rot = cv["compass_rot (direction tasks)"]
        up = rot.get("0")
        turned, tn = _merge([rot.get(k) for k in ("90", "180", "270")])
        dims = cv["show_dims (area tasks)"]
        deg = cv["degrade"]
        charts = [
            vbars("More rooms, more mistakes", [(k, v["acc"], v["n"]) for k, v in rooms.items()],
                  note="Accuracy by number of rooms in the plan."),
            vbars("The north arrow trap", [("north up", up["acc"] if up else None, up["n"] if up else 0),
                                           ("arrow turned", turned, tn)],
                  note="Direction questions. When the arrow is turned the model still treats 'up' as north."),
            vbars("Reading vs measuring", [("sizes printed", dims.get("True", {}).get("acc"), dims.get("True", {}).get("n", 0)),
                                           ("scale bar only", dims.get("False", {}).get("acc"), dims.get("False", {}).get("n", 0))],
                  note="Area questions with and without dimensions written on the plan."),
            vbars("Scan quality barely matters", [(f"level {k}", v["acc"], v["n"]) for k, v in deg.items()],
                  note="0 = clean, 3 = rotated, blurred, noisy, JPEG."),
        ]
        sections.append('<section class="card"><h2>Where it breaks</h2><p class="lede">Each chart turns one '
                        'difficulty knob of the generator and keeps everything else random.</p>'
                        f'<div class="grid2">{"".join(charts)}</div></section>')

    if main_tag:
        for x in ([run_dir] if manifest.get("kind") == "metamorphic" else []) + [Path(e) for e in extra]:
            fams = json.loads((x / "manifest.json").read_text(encoding="utf-8"))["config"].get("families") or []
            what = ("compass directions" if fams == ["direction"] else
                    "other question types" if fams else x.name)
            sections.append(consistency_section(x, f"Label-free check: {what}"))
        tw = models[main_tag].get("twins")
        if tw:
            sections.append(
                '<section class="card"><h2>Twin drawings: does one small change flip the answer?</h2>'
                '<p class="lede">Each twin is the same plan with exactly one change (one door added, or a wrong '
                'total printed), so the right answer changes.</p><table><tr><th>Twin pairs</th>'
                '<th class="n">Both right</th><th class="n">Only one right</th><th class="n">Same answer to both</th></tr>'
                f'<tr><td>{tw["pairs"]}</td><td class="n">{100 * tw["both_correct"]:.0f}%</td>'
                f'<td class="n">{100 * tw["one_correct"]:.0f}%</td><td class="n">{100 * tw["same_reply_both"]:.0f}%</td>'
                '</tr></table></section>')

        gal = _gallery(run_dir, tasks, main_tag)
        if gal:
            sections.append(f'<section class="card"><h2>Real mistakes</h2><p class="lede">Questions the model got '
                            f'wrong, with the answer our two independent checks agreed on.</p>'
                            f'<div class="gallery">{gal}</div></section>')

    if selftest:
        rows = ""
        for k, v in selftest["mutations"].items():
            cg, ms = v.get("caught", 0), v.get("missed", 0)
            rate = f"{100 * cg / (cg + ms):.0f}%" if cg + ms else "-"
            cls = "ok" if cg + ms and ms == 0 else "bad" if ms else ""
            rows += (f'<tr><td>{_e(MUTATION_LABEL.get(k, k))}</td><td class="n">{cg}</td><td class="n">{ms}</td>'
                     f'<td class="n">{v.get("n/a", 0)}</td><td class="n {cls}">{rate}</td></tr>')
        un = selftest["unmodified"].get("accepted", 0)
        sections.append(
            '<section class="card"><h2>Can the checker be fooled?</h2><p class="lede">We break the drawing on '
            'purpose but keep the old answer, then see whether the pixel check notices. Unmodified drawings: '
            f'{un}/{selftest["plans"]} accepted. Swapped room labels are not caught because the checker does '
            'not read text (no OCR); that limit is stated, not hidden.</p><table><tr><th>Break</th>'
            '<th class="n">Caught</th><th class="n">Missed</th><th class="n">Not applicable</th>'
            f'<th class="n">Catch rate</th></tr>{rows}</table></section>')

    f = manifest.get("funnel", {})
    rows = ""
    if "seed" in manifest["config"]:
        rows += f'<tr><td>Seed</td><td>{manifest["config"]["seed"]}</td></tr>'
    rows += f'<tr><td>tasks.jsonl sha256</td><td><code>{_e(manifest["tasks_sha256"])}</code></td></tr>'
    if f:
        rows += (f'<tr><td>Candidate plans drawn</td><td>{f.get("candidates")}</td></tr>'
                 f'<tr><td>Rejected as unrealistic or unclear</td><td>'
                 + _e(", ".join(f"{k.split(':', 1)[1]}: {v}" for k, v in f.items()
                                if k.startswith(("reject:", "q_ambiguous")))) + '</td></tr>')
    sections.append(
        '<section class="card"><h2>Repeatable to the byte</h2><p class="lede">The same inputs rebuild every image '
        'and question exactly. <code>python -m planproof verify</code> regenerates the set and compares hashes.</p>'
        f'<table>{rows}</table></section>')

    doc = (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" '
           f'content="width=device-width,initial-scale=1"><title>PlanProof results</title><style>{CSS}</style></head>'
           f'<body class="viz-root"><main><h1>PlanProof</h1><p class="sub">Verified floor plan questions for testing '
           f'vision AI - task set <code>{_e(run_dir.as_posix())}</code></p><div class="tiles">{tiles_html}</div>'
           f'{"".join(sections)}</main><div id="tip" role="tooltip"></div><script>{JS}</script></body></html>')
    p = run_dir / "dashboard.html"
    p.write_text(doc, encoding="utf-8", newline="\n")
    return p
