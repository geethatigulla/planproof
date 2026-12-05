"""Build the read-only online copy of `python -m planproof ui` for GitHub Pages.

    git archive HEAD samples examples planproof | tar -x -C SRC
    python scripts/build_site.py SRC OUT

SRC is a clean export of the repo, so only committed sample sets are published
(never out/). OUT gets index.html, api/*.json and files/; push it to the
gh-pages branch to publish at https://geethatigulla.github.io/planproof/.

Every GET the page makes is answered from JSON written here by the same functions
the local server uses. Checks (POST) need a model key and a local server, so the
online copy explains how to run them instead. No key is read or written.
"""
import json
import re
import shutil
import sys
from pathlib import Path

SRC, OUT = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
sys.path.insert(0, str(SRC))
from planproof import ui  # noqa: E402
from planproof.evaluate import load_tasks  # noqa: E402
from planproof.grading import score  # noqa: E402

ui.SET_ROOTS = ("samples",)
if OUT.exists():
    shutil.rmtree(OUT)
(OUT / "api").mkdir(parents=True)


def dump(name, obj):
    (OUT / "api" / name).write_text(json.dumps(obj, default=str, separators=(",", ":")), encoding="utf-8")


def slug(path):
    return re.sub(r"[^A-Za-z0-9]+", "_", path)


st = ui.status(SRC)
st["keys"] = {k: False for k in st["keys"]}
st["static"] = True
dump("status.json", st)
dump("overview.json", ui.overview(SRC))
sets = ui.find_sets(SRC)
for s in sets:
    s.pop("mtime", None)
dump("sets.json", sets)

for s in sets:
    d = SRC / s["path"]
    kind = json.loads((d / "manifest.json").read_text(encoding="utf-8")).get("kind")
    dump(f"set_{slug(s['path'])}.json", ui.meta_view(SRC, d) if kind == "metamorphic" else ui.answer_key_view(SRC, d))
    # every task with every model's reply; the page filters and pages them itself
    evals = ui._load_evals(d)
    rows = []
    for t in load_tasks(d):
        row = {"id": t["id"], "image": ui._rel(SRC, d / t["image"]), "question": t["question"],
               "family": t["family"], "tier": t.get("tier"), "answer": t["answer"],
               "knobs": t.get("knobs", {}), "variant": t.get("variant"), "by_model": {}}
        for tag, ev in evals.items():
            r = ev["res"].get(t["id"])
            if r:
                sc = score(t, r["reply"])
                row["by_model"][tag] = {"reply": r["reply"], "parsed": sc["parsed"], "correct": sc["correct"]}
        rows.append(row)
    dump(f"tasks_{slug(s['path'])}.json", ui._json_safe({"page_size": ui.PAGE_SIZE, "rows": rows}))

# files the page can show: images, dashboards and examples
for top in ("samples", "examples"):
    shutil.copytree(SRC / top, OUT / "files" / top)
fonts = SRC / "planproof" / "static" / "fonts"
if fonts.is_dir():                       # the page loads them from fonts/, next to itself
    shutil.copytree(fonts, OUT / "fonts")

SHIM = r"""<style>#key{display:none!important}</style>
<script>
// Online copy: answer the page's API calls from the JSON files next to this page.
const STATIC_MSG = "This is the read-only online copy. To check your own plans, run: python -m planproof ui";
const slugOf = p => p.replace(/[^A-Za-z0-9]+/g, "_");
const jget = async f => (await fetch("api/" + f)).json();
const jres = (obj, code = 200) => new Response(JSON.stringify(obj), {status: code, headers: {"Content-Type": "application/json"}});
async function staticFetch(path, opt) {
  const u = new URL(path, "http://x/"), q = u.searchParams;
  if (opt && opt.method === "POST") return jres({error: STATIC_MSG}, 400);
  if (u.pathname === "/api/status") return jres(await jget("status.json"));
  if (u.pathname === "/api/overview") return jres(await jget("overview.json"));
  if (u.pathname === "/api/sets") return jres(await jget("sets.json"));
  if (u.pathname === "/api/set") return jres(await jget("set_" + slugOf(q.get("path") || "") + ".json"));
  if (u.pathname === "/api/job") return jres({error: STATIC_MSG}, 400);
  if (u.pathname === "/api/tasks") {
    const all = await jget("tasks_" + slugOf(q.get("path") || "") + ".json");
    const model = q.get("model") || null, fam = q.get("family") || null, wrong = q.get("only_wrong") === "1";
    const off = Math.max(0, parseInt(q.get("offset") || "0", 10) || 0);
    const rows = [];
    for (const t of all.rows) {
      if (fam && t.family !== fam) continue;
      const r = model ? t.by_model[model] : null;
      if (model && !r) continue;
      if (wrong && (!r || r.correct !== false)) continue;
      const {by_model, ...row} = t;
      rows.push({...row, reply: r ? r.reply : null, parsed: r ? r.parsed : null, correct: r ? r.correct : null});
    }
    return jres({total: rows.length, offset: off, rows: rows.slice(off, off + all.page_size)});
  }
  return fetch(path, opt);
}
</script>
<div id="online-note" style="position:fixed;left:50%;bottom:16px;transform:translateX(-50%);z-index:9999;background:#0b0b0c;color:#fff;border:1px solid rgba(198,244,50,.5);border-radius:999px;padding:10px 18px;font:500 13px/1.3 system-ui,sans-serif;box-shadow:0 8px 30px rgba(0,0,0,.4);max-width:92vw;text-align:center">
  Online copy with saved results. To check your own plans, run <code style="color:#c6f432">python -m planproof ui</code> locally.
  <a href="https://github.com/geethatigulla/planproof" style="color:#c6f432;margin-left:8px">GitHub</a>
  <button onclick="this.parentNode.remove()" style="margin-left:10px;background:none;border:0;color:#fff;cursor:pointer;font-size:14px" aria-label="Close">×</button>
</div>
"""

page = (SRC / "planproof" / "static" / "ui.html").read_text(encoding="utf-8")
for a, b in [('const fileUrl = p => "/files/"', 'const fileUrl = p => "files/"'),
             ("const r = await fetch(path, opt);", "const r = await staticFetch(path, opt);")]:
    assert a in page, a
    page = page.replace(a, b)
i = page.index("<script")
page = page[:i] + SHIM + page[i:]
(OUT / "index.html").write_text(page, encoding="utf-8")
(OUT / ".nojekyll").write_text("", encoding="utf-8")
print("sets:", [s["path"] for s in sets])
print("site:", OUT, sum(f.stat().st_size for f in OUT.rglob("*") if f.is_file()) // 1024, "KB")
