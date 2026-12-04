"""Evaluation, caching, reports, dashboard, redlite, commands and packaging."""
import ast
import json
import shutil
import sys
from pathlib import Path

import pytest

from planproof import evaluate as ev
from planproof.cli import main
from planproof.evaluate import evaluate, load_tasks, stratified_sample
from planproof.models import BLIND_NOTE
from planproof.report import build_report, write_markdown

ROOT = Path(__file__).resolve().parents[1]


class FakeModel:
    """Answers with the gold answer, except it fails on chosen ids and treats every direction as 'N'."""
    calls: list = []
    fail_ids: set = set()

    def __init__(self, model, **_):
        self.model = model

    def ask(self, prompt, image_path):
        FakeModel.calls.append((prompt, image_path))
        t = FakeModel.by_prompt[(prompt.replace(f"\n{BLIND_NOTE}", ""), Path(image_path).name if image_path else None)]
        if t["id"] in FakeModel.fail_ids:
            raise RuntimeError("HTTP 429: quota")
        if image_path is None:
            return "I cannot see an image"
        if t["answer_type"] == "direction":
            return "N"
        a = t["answer"]
        return ", ".join(a) if isinstance(a, list) else str(a)


@pytest.fixture()
def fake_set(tmp_path, small_set, monkeypatch):
    src, _ = small_set
    out = tmp_path / "set"
    shutil.copytree(src, out)
    tasks = load_tasks(out)
    FakeModel.by_prompt = {}
    for t in tasks:
        FakeModel.by_prompt[(t["prompt"], Path(t["image"]).name)] = t
        FakeModel.by_prompt.setdefault((t["prompt"], None), t)
    FakeModel.calls, FakeModel.fail_ids = [], set()
    monkeypatch.setattr(ev, "Gemini", FakeModel)
    return out, tasks


def test_sample_is_deterministic_balanced_and_keeps_twins(small_set):
    out, _ = small_set
    tasks = load_tasks(out)
    a, b = stratified_sample(tasks, 20), stratified_sample(tasks, 20)
    assert [t["id"] for t in a] == [t["id"] for t in b]
    ids = {t["id"] for t in a}
    for t in a:
        if t.get("twin_group"):
            assert sum(x["twin_group"] == t["twin_group"] for x in a) == 2
    assert stratified_sample(tasks, None) == tasks
    assert len(ids) >= 20


def test_failed_calls_are_recorded_and_retried_next_run(fake_set):
    out, tasks = fake_set
    FakeModel.fail_ids = {tasks[0]["id"], tasks[1]["id"]}
    evaluate(out, "gemini", "fake", rpm=0, log=lambda *_: None)
    lines = [json.loads(l) for l in (out / "evals" / "gemini-fake" / "responses.jsonl").read_text().splitlines()]
    assert sum(r["error"] is not None for r in lines) == 2
    FakeModel.calls.clear()
    FakeModel.fail_ids = set()
    evaluate(out, "gemini", "fake", rpm=0, log=lambda *_: None)
    assert len(FakeModel.calls) == 2                   # only the two failures are asked again
    FakeModel.calls.clear()
    evaluate(out, "gemini", "fake", rpm=0, log=lambda *_: None)
    assert FakeModel.calls == []                       # fully cached


def test_blind_mode_never_sends_the_image(fake_set):
    out, _ = fake_set
    evaluate(out, "gemini", "fake", rpm=0, blind=True, log=lambda *_: None)
    assert FakeModel.calls and all(img is None and BLIND_NOTE in p for p, img in FakeModel.calls)


def test_report_regrades_and_measures_what_the_model_ignores(fake_set):
    out, tasks = fake_set
    evaluate(out, "gemini", "fake", rpm=0, log=lambda *_: None)
    evaluate(out, "gemini", "fake", rpm=0, blind=True, log=lambda *_: None)
    evaluate(out, "prior", "majority", log=lambda *_: None)
    rep = build_report(out)
    m = rep["models"]["gemini-fake"]
    dirs = [t for t in tasks if t["answer_type"] == "direction"]
    expect_wrong = sum(t["answer"] != "N" for t in dirs)
    assert m["overall"]["n"] == len(tasks)
    assert round(m["overall"]["acc"] * len(tasks)) == len(tasks) - expect_wrong
    assert rep["models"]["gemini-fake-blind"]["overall"]["acc"] < 0.2
    assert "gemini-fake" in rep["image_minus_blind"]
    assert set(m["curves"]) >= {"n_rooms", "degrade", "abbrev"}
    if any(t.get("twin_group") for t in tasks):
        assert m["twins"]["pairs"] >= 1
    p = write_markdown(rep, out)
    text = p.read_text(encoding="utf-8")
    for heading in ("## Accuracy by model", "## Accuracy by question family", "## Does the model actually look?"):
        assert heading in text
    assert json.loads((out / "results.json").read_text())["models"]


def test_dashboard_is_one_self_contained_page(fake_set):
    from planproof.dashboard import build_dashboard

    out, _ = fake_set
    evaluate(out, "gemini", "fake", rpm=0, log=lambda *_: None)
    html = build_dashboard(out).read_text(encoding="utf-8")
    assert "<h1>PlanProof</h1>" in html and "<svg" in html
    assert "http://" not in html.replace("http://www.w3.org", "") and "https://" not in html   # works offline


def test_label_free_pipeline_end_to_end(fake_set, tmp_path):
    from planproof.dashboard import build_dashboard
    from planproof.metamorphic import MetaConfig, build_meta

    out, _ = fake_set
    meta = tmp_path / "meta"
    build_meta(MetaConfig(from_run=str(out), families=["direction", "room_count"], transforms=["rot90"]), meta,
               log=lambda *_: None)
    tasks = load_tasks(meta)
    FakeModel.by_prompt = {(t["prompt"], Path(t["image"]).name): t for t in tasks}
    evaluate(meta, "gemini", "fake", rpm=0, log=lambda *_: None)
    c = build_report(meta)["models"]["gemini-fake"]["consistency"]
    # the fake always answers 'N' for directions and the truth for counts: never inconsistent
    assert c["provably_wrong"] == 0 and c["judged"] == len({t["meta_group"] for t in tasks})
    assert "Label-free check" in build_dashboard(meta).read_text(encoding="utf-8")


def test_redlite_scores_match_our_grader(tmp_path, small_set, monkeypatch):
    pytest.importorskip("redlite")
    from planproof.redlite_adapter import prior_model, run_redlite

    src, _ = small_set
    out = tmp_path / "set"
    shutil.copytree(src, out)
    evaluate(out, "prior", "majority", log=lambda *_: None)
    monkeypatch.setenv("REDLITE_DATA_DIR", str(tmp_path / "redlite"))
    r = run_redlite(out, prior_model(out))
    ours = build_report(out)["models"]["prior-majority"]["overall"]["score"]
    assert r["score_summary"]["count"] == len(load_tasks(out))
    assert abs(r["score_summary"]["mean"] - ours) < 1e-3


def test_redlite_messages_carry_the_image_and_hide_the_task_id(small_set):
    pytest.importorskip("redlite")
    from planproof.redlite_adapter import _split, planproof_dataset

    out, _ = small_set
    item = next(iter(planproof_dataset(out, sample=5)))
    content = item["messages"][-1]["content"]
    assert "[planproof-image: " in content and "[planproof-task: " in content
    prompt, image = _split(content)
    assert Path(image).exists() and "planproof-task" not in prompt and "planproof-image" not in prompt


def test_gemini_request_sends_image_and_keeps_key_out_of_the_url(monkeypatch, small_set):
    from planproof import models

    out, _ = small_set
    seen = {}

    def fake_post(url, headers, body, **_):
        seen.update(url=url, headers=headers, body=body)
        return {"candidates": [{"content": {"parts": [{"text": "thinking", "thought": True}, {"text": "4"}]}}]}

    monkeypatch.setattr(models, "_post", fake_post)
    monkeypatch.setenv("GEMINI_API_KEY", "test-key-not-real")
    img = next((out / "images").glob("*.png"))
    reply = models.Gemini("gemini-x").ask("How many rooms?", str(img))
    assert reply == "4"                                  # thought parts are dropped
    assert "test-key-not-real" not in seen["url"]
    assert seen["headers"]["x-goog-api-key"] == "test-key-not-real"
    parts = seen["body"]["contents"][0]["parts"]
    assert parts[0]["inline_data"]["mime_type"] == "image/png" and parts[1]["text"] == "How many rooms?"
    assert seen["body"]["generationConfig"]["temperature"] == 0


def test_offline_demo_runs_end_to_end(tmp_path, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    out = tmp_path / "demo"
    assert main(["demo", "--n", "6", "--out", str(out)]) == 0
    for f in ("tasks.jsonl", "manifest.json", "report.md", "dashboard.html", "selftest.json"):
        assert (out / f).exists(), f


def test_every_third_party_import_is_in_requirements():
    req = (ROOT / "requirements.txt").read_text().lower()
    names = {"PIL": "pillow", "numpy": "numpy", "scipy": "scipy", "requests": "requests", "redlite": "redlite"}
    stdlib = set(sys.stdlib_module_names)
    for py in (ROOT / "planproof").glob("*.py"):
        for node in ast.walk(ast.parse(py.read_text(encoding="utf-8"))):
            mods = []
            if isinstance(node, ast.Import):
                mods = [a.name.split(".")[0] for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                mods = [node.module.split(".")[0]]
            for mod in mods:
                if mod in stdlib or mod == "planproof":
                    continue
                assert mod in names and names[mod] in req, f"{py.name} imports {mod}, missing from requirements.txt"


def test_no_api_keys_or_personal_data_in_the_repo():
    import re

    pat = re.compile(r"AIza[0-9A-Za-z_\-]{30,}|sk-[A-Za-z0-9]{20,}|@gmail\.com")
    for p in ROOT.rglob("*"):
        if p.is_file() and p.suffix in {".py", ".md", ".txt", ".toml", ".json", ".yml", ".cfg", ""} \
                and "out" not in p.parts and ".git" not in p.parts:
            assert not pat.search(p.read_text(encoding="utf-8", errors="ignore")), p


def test_audit_passes_on_true_claims_and_fails_on_edited_ones(fake_set, tmp_path):
    from planproof.audit import collect, run_audit

    out, _ = fake_set
    evaluate(out, "gemini", "fake", rpm=0, log=lambda *_: None)
    evaluate(out, "prior", "majority", log=lambda *_: None)
    claims = collect(out, [], None, "", quick=True)
    readme = tmp_path / "README.md"
    readme.write_text("\n".join(c.readme for c in claims), encoding="utf-8")
    assert run_audit(out, [], None, readme, quick=True) == 0
    first = next(c for c in claims if c.readme.endswith("%"))
    readme.write_text(readme.read_text(encoding="utf-8").replace(first.readme, "99.9%"), encoding="utf-8")
    assert run_audit(out, [], None, readme, quick=True) == 1
