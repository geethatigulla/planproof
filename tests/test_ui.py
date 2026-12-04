"""The local web UI: API answers, safety checks, and a full check run with a fake model."""
import base64
import http.client
import json
import shutil
import threading
import time
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

import planproof.evaluate as ev
import planproof.ui as ui_mod
from planproof.ui import Jobs, make_handler

ROOT = Path(__file__).resolve().parents[1]
SECRET = "test-key-value-that-must-never-reach-the-page"


@pytest.fixture()
def ui(tmp_path, small_set, monkeypatch):
    """A UI server on a free port, reading a project folder with one sample set."""
    src, _ = small_set
    shutil.copytree(src, tmp_path / "samples" / "run")
    shutil.copytree(ROOT / "examples", tmp_path / "examples")
    (tmp_path / "secret.txt").write_text("outside the allowed folders", encoding="utf-8")
    monkeypatch.chdir(tmp_path)                       # the UI runs from the project folder
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(tmp_path, Jobs()))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield tmp_path, srv.server_address[1]
    srv.shutdown()
    srv.server_close()


def call(port, path, body=None, host="127.0.0.1", origin=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
    headers = {"Host": host}
    if origin:
        headers["Origin"] = origin
    if body is None:
        c.request("GET", path, headers=headers)
    else:
        headers["Content-Type"] = "application/json"
        c.request("POST", path, json.dumps(body), headers)
    r = c.getresponse()
    data = r.read()
    c.close()
    ctype = r.getheader("Content-Type") or ""
    return r.status, (json.loads(data) if "json" in ctype else data)


def image_item(root, name="plan.png"):
    png = next((root / "examples" / "plans").glob("*.png")).read_bytes()
    return {"name": name, "data": "data:image/png;base64," + base64.b64encode(png).decode()}


def wait_job(port, jid, timeout=120):
    t0 = time.time()
    while time.time() - t0 < timeout:
        code, job = call(port, f"/api/job?id={jid}")
        assert code == 200
        if job["state"] != "running":
            return job
        time.sleep(0.2)
    raise AssertionError("job did not finish")


def test_page_and_status_never_contain_the_key(ui, monkeypatch):
    root, port = ui
    monkeypatch.setenv("GEMINI_API_KEY", SECRET)
    code, page = call(port, "/")
    assert code == 200 and b"PlanProof" in page and SECRET.encode() not in page
    code, st = call(port, "/api/status")
    assert code == 200 and st["keys"]["gemini"] is True and st["keys"]["openai"] is False
    assert SECRET not in json.dumps(st)
    assert len(st["example_plans"]) == 3 and st["default_questions"]


def test_lists_sets_and_shows_an_answer_key_set(ui):
    root, port = ui
    ev.evaluate(root / "samples" / "run", "prior", "majority", log=lambda *_: None)
    code, sets = call(port, "/api/sets")
    assert code == 200 and [s["path"] for s in sets] == ["samples/run"]
    assert sets[0]["models"] == ["prior-majority"]
    code, view = call(port, "/api/set?path=samples/run")
    assert code == 200 and view["kind"] == "answer_key" and view["models"][0]["overall"]["n"] > 0
    code, page = call(port, "/api/tasks?path=samples/run&model=prior-majority&only_wrong=1")
    assert code == 200 and page["total"] > 0
    assert all(r["correct"] is False for r in page["rows"]) and len(page["rows"]) <= 24
    code, img = call(port, "/files/" + page["rows"][0]["image"])
    assert code == 200 and img[:4] == b"\x89PNG"


@pytest.mark.parametrize("path", ["/files/secret.txt", "/files/../secret.txt", "/files/samples/../secret.txt",
                                  "/files/%2e%2e/secret.txt", "/api/set?path=../", "/api/set?path=examples"])
def test_refuses_files_outside_the_allowed_folders(ui, path):
    _, port = ui
    code, body = call(port, path)
    assert code in (400, 404) and b"outside" not in json.dumps(body).encode()


def test_refuses_other_hosts_and_origins(ui):
    _, port = ui
    assert call(port, "/api/status", host="evil.example")[0] == 403
    assert call(port, "/api/check", {"images": []}, origin="https://evil.example")[0] == 403


def test_rejects_bad_input_with_a_message(ui):
    root, port = ui
    q = [{"question": "How many rooms?", "answer_type": "int"}]
    for body, msg in [({"images": [], "questions": q, "transforms": ["pad"]}, "image"),
                      ({"images": [{"name": "x.png", "data": "bm90IGFuIGltYWdl"}], "questions": q,
                        "transforms": ["pad"]}, "not an image"),
                      ({"images": [image_item(root)], "questions": [], "transforms": ["pad"]}, "question"),
                      ({"images": [image_item(root)], "questions": [{"question": "x", "answer_type": "colour"}],
                        "transforms": ["pad"]}, "answer type"),
                      ({"images": [image_item(root)], "questions": q, "transforms": []}, "edit")]:
        code, r = call(port, "/api/check", body)
        assert code == 400 and msg in r["error"], (body, r)


def test_check_without_a_key_writes_the_copies_and_says_so(ui):
    root, port = ui
    body = {"images": [image_item(root)], "transforms": ["rot90", "pad"],
            "questions": [{"question": "How many rooms?", "answer_type": "int"}]}
    code, r = call(port, "/api/check", body)
    assert code == 200 and r["has_key"] is False and r["total"] == 3
    job = wait_job(port, r["job"])
    assert job["state"] == "no_key" and "GEMINI_API_KEY" in job["message"]
    code, view = call(port, "/api/set?path=" + r["path"])
    assert view["kind"] == "metamorphic" and view["models"] == []
    assert [v["transform"] for v in view["preview"][0]["versions"]] == ["orig", "rot90", "pad"]


class TurnSensitiveModel:
    """Says 5 rooms, except on the copy turned 90 degrees where it says 6."""

    def __init__(self, model, **_):
        pass

    def ask(self, prompt, image_path):
        if "NE, E, SE" in prompt:                  # the direction question
            return "N"
        return "6" if image_path.endswith("__rot90.png") else "5"


def test_check_with_a_model_finds_the_answer_that_changed(ui, monkeypatch):
    root, port = ui
    monkeypatch.setenv("GEMINI_API_KEY", SECRET)
    monkeypatch.setattr(ev, "Gemini", TurnSensitiveModel)
    monkeypatch.setattr(ui_mod, "CHECK_RPM", 0)
    body = {"images": [image_item(root, "a.png"), image_item(root, "b.png")], "transforms": ["rot90", "pad", "jpeg"],
            "questions": [{"question": "How many rooms?", "answer_type": "int", "answer": "5"},
                          {"question": "Which way does the entrance face?", "answer_type": "direction"}]}
    code, r = call(port, "/api/check", body)
    assert code == 200 and r["has_key"] and r["total"] == 2 * 2 * 4
    job = wait_job(port, r["job"])
    assert job["state"] == "done" and job["done"] == 16 and job["errors"] == 0
    code, view = call(port, "/api/set?path=" + r["path"])
    m = view["models"][0]
    assert m["summary"]["judged"] == 4 and m["summary"]["provably_wrong"] == 2
    wrong = [g for g in m["groups"] if g["status"] == "provably_wrong"]
    assert all(g["question"] == "How many rooms?" for g in wrong)
    v = {x["transform"]: x for x in wrong[0]["versions"]}
    assert v["rot90"]["flipped"] and v["rot90"]["parsed"] == 6 and v["rot90"]["right"] is False
    assert v["orig"]["right"] is True and not v["pad"]["flipped"]
    assert m["groups"][0]["status"] == "provably_wrong"          # problems listed first
    assert m["summary"]["validation"]["caught_without_key"] == 2
    code, sets = call(port, "/api/sets")
    assert any(s["ui_job"] and s["path"] == r["path"] for s in sets)


def test_verify_button_rebuilds_the_set(ui):
    _, port = ui
    code, r = call(port, "/api/verify", {"path": "samples/run"})
    assert code == 200
    job = wait_job(port, r["job"], timeout=300)
    assert job["state"] == "done" and job["passed"] is True
    assert any("REPEATABILITY: PASS" in line for line in job["log"])


DIRS = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"]
TURNS = {"orig": 0, "rot90": 1, "rot180": 2, "rot270": 3}


def _direction_set(root, write_meta=True, only=None):
    """A label-free direction set whose replies come from a model that reads the top of the page as north."""
    from planproof.metamorphic import MetaConfig, build_meta

    out = root / "samples" / "labelfree_directions"
    build_meta(MetaConfig(from_run=str(root / "samples" / "run"), families=["direction"],
                          transforms=["rot90", "rot180", "rot270"]), out, log=lambda *_: None)
    tasks = [json.loads(l) for l in (out / "tasks.jsonl").read_text(encoding="utf-8").splitlines()]
    ev_dir = out / "evals" / "gemini-page-up-model"
    ev_dir.mkdir(parents=True)
    keep = tasks if only is None else tasks[:only]
    with open(ev_dir / "responses.jsonl", "w", encoding="utf-8") as fh:
        for t in keep:
            cr = t["knobs"]["compass_rot"]
            k = cr // 90 if t["transform"] == "north_up" else TURNS[t["transform"]]
            angle = DIRS.index(t["answer"]) * 45 + cr - 90 * k        # what "up = north" gives
            fh.write(json.dumps({"id": t["id"], "reply": DIRS[(angle // 45) % 8], "error": None}) + "\n")
    if write_meta:
        (ev_dir / "meta.json").write_text(json.dumps({"task_ids": [t["id"] for t in tasks], "blind": False}))
    return out, tasks


def test_set_view_shows_answers_while_a_run_is_still_going(ui):
    root, port = ui
    out, tasks = _direction_set(root, write_meta=False, only=7)      # no meta.json yet: run not finished
    code, view = call(port, "/api/set?path=samples/labelfree_directions")
    m = view["models"][0]
    assert m["summary"]["answers"] == 7 and m["summary"]["tasks"] == len(tasks)
    statuses = {g["status"] for g in m["groups"]}
    assert "pending" in statuses
    waiting = [v for g in m["groups"] for v in g["versions"] if v["answered"] is False]
    assert len(waiting) == len(tasks) - 7
    order = [g["status"] for g in m["groups"]]
    first_pending = order.index("pending")
    assert all(s == "pending" for s in order[first_pending:])          # answered questions are listed first


def test_page_has_the_home_view_and_keeps_the_app_views(ui):
    _, port = ui
    code, page = call(port, "/")
    assert code == 200
    for marker in [b'id="view-home"', b'id="view-check"', b'id="view-results"', b'data-view="home"',
                   b'id="useExamples"', b'id="run"', b'id="sets"']:
        assert marker in page, marker
    assert b"https://" not in page.split(b"<script>")[0].replace(b"https://api.openai.com/v1", b"")  # nothing loaded from other sites


def test_overview_numbers_come_from_the_saved_sets(ui):
    root, port = ui
    ev.evaluate(root / "samples" / "run", "prior", "majority", log=lambda *_: None)
    code, o = call(port, "/api/overview")
    assert code == 200 and o["run"]["path"] == "samples/run" and o["label_free"] == []
    man = json.loads((root / "samples" / "run" / "manifest.json").read_text(encoding="utf-8"))
    assert o["run"]["counts"]["tasks"] == man["counts"]["tasks"]
    assert o["run"]["repeat_files"] == len(man["image_sha256"])
    assert o["run"]["models"]["prior"]["tag"] == "prior-majority" and "main" not in o["run"]["models"]
    st = json.loads((root / "samples" / "run" / "selftest.json").read_text(encoding="utf-8")) \
        if (root / "samples" / "run" / "selftest.json").exists() else None
    assert (o["selftest"] is None) == (st is None)
    f = o["examples"]["factory"]
    assert f["tasks"] and call(port, "/files/" + f["image"])[1][:4] == b"\x89PNG"

    _direction_set(root)                                      # a new label-free set: the cached numbers refresh
    code, o = call(port, "/api/overview")
    lf = o["label_free"][0]
    assert lf["path"] == "samples/labelfree_directions" and lf["judged"] > 0
    assert lf["provably_wrong"] == lf["judged"]               # the page-up model changes its answer on every turn
    assert lf["validation"]["false_alarms"] == 0


def test_overview_in_an_empty_folder(tmp_path):
    o = ui_mod.overview(tmp_path)
    assert o == {"run": None, "selftest": None, "label_free": [], "examples": {}}
