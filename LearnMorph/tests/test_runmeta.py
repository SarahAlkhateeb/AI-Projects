"""run.json / usage.jsonl bookkeeping. No API calls: responses are hand-made dicts in the API's shape."""
import argparse
import json

import pytest

import runmeta

ARGS = argparse.Namespace(config="config.json", run="t1", stop_after=None)
MODELS = {"writer": "model-a", "judge": "model-b"}
RESPONSE = {"model": "model-a-20260101", "stop_reason": "end_turn",
            "usage": {"input_tokens": 100, "output_tokens": 20, "cache_creation_input_tokens": None,
                      "cache_read_input_tokens": 5, "service_tier": "standard"}}


@pytest.fixture
def run_dir(tmp_path):
    yield tmp_path
    runmeta._state.update(dir=None, script=None, rows=[])  # so later tests record nothing


def test_run_json_and_usage(run_dir, capsys):
    runmeta.start(run_dir, ARGS, MODELS, {"topic": "A", "max_rounds": 3})
    runmeta.record("model-a", RESPONSE)
    runmeta.record("model-b", {**RESPONSE, "model": "model-b-20260101"})
    runmeta.log_total()

    meta = json.loads((run_dir / "run.json").read_text())
    assert meta["config"] == {"topic": "A", "max_rounds": 3}
    assert meta["created_at"]
    (inv,) = meta["invocations"]
    assert inv["models"] == MODELS and inv["args"]["run"] == "t1" and inv["started_at"]

    rows = [json.loads(line) for line in (run_dir / "usage.jsonl").read_text().splitlines()]
    assert [r["model_requested"] for r in rows] == ["model-a", "model-b"]
    assert rows[0]["model"] == "model-a-20260101" and rows[0]["input_tokens"] == 100
    assert "2 calls, in=200 out=40" in (run_dir / "log.md").read_text()
    assert "WARNING" not in capsys.readouterr().err


def test_resume_with_same_config_is_quiet(run_dir, capsys):
    for _ in range(2):
        runmeta.start(run_dir, ARGS, MODELS, {"topic": "A"})
    assert len(json.loads((run_dir / "run.json").read_text())["invocations"]) == 2
    assert capsys.readouterr().err == ""


def test_resume_with_different_config_warns_loudly(run_dir, capsys):
    runmeta.start(run_dir, ARGS, MODELS, {"topic": "A", "max_rounds": 3})
    runmeta.start(run_dir, ARGS, MODELS, {"topic": "B", "max_rounds": 3})
    err = capsys.readouterr().err
    assert "DIFFERENT CONFIG" in err and '"A"' in err and '"B"' in err
    meta = json.loads((run_dir / "run.json").read_text())
    assert meta["config"]["topic"] == "A"  # the original stays the reference
    assert meta["invocations"][1]["config_keys_changed"] == ["topic"]
    assert "WARNING" in (run_dir / "log.md").read_text()


def test_resume_with_different_models_warns(run_dir, capsys):
    runmeta.start(run_dir, ARGS, MODELS, {"topic": "A"})
    runmeta.start(run_dir, ARGS, {**MODELS, "writer": "model-c"}, {"topic": "A"})
    assert "DIFFERENT MODELS" in capsys.readouterr().err


def test_record_outside_a_run_is_a_noop(tmp_path):
    runmeta.record("model-a", RESPONSE)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("module", ["learnmorph", "learnmorph_video"])
def test_llm_helpers_record_usage(module, run_dir, monkeypatch):
    """Both scripts have their own llm(); each must log the usage of every API response."""
    import importlib
    import io
    import urllib.request

    mod = importlib.import_module(module)
    body = json.dumps({**RESPONSE, "content": [{"type": "text", "text": "hello"}]}).encode()
    monkeypatch.setattr(urllib.request, "urlopen", lambda req, timeout=None: io.BytesIO(body))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key-not-real")
    monkeypatch.setattr(mod, "CACHE_DIR", None, raising=False)

    runmeta.start(run_dir, ARGS, MODELS)
    assert mod.llm("system", "user", model="model-a") == "hello"
    (row,) = [json.loads(line) for line in (run_dir / "usage.jsonl").read_text().splitlines()]
    assert row["model_requested"] == "model-a" and row["output_tokens"] == 20


# ---- resuming runs made before run.json existed


def stage_files(run_dir):
    (run_dir / "scripts").mkdir()
    (run_dir / "scripts" / "t_beats.json").write_text("[]")


@pytest.mark.parametrize("config", [{"topic": "A"}, None])
def test_stage_files_without_run_json_warn(run_dir, capsys, config):
    stage_files(run_dir)
    runmeta.start(run_dir, ARGS, MODELS, config)
    assert "UNKNOWN CONFIG" in capsys.readouterr().err


def test_first_config_after_a_config_less_run_json_warns(run_dir, capsys):
    """learnmorph_video.py creates run.json without a config; learnmorph.py must not adopt its own silently."""
    stage_files(run_dir)
    runmeta.start(run_dir, ARGS, MODELS)
    capsys.readouterr()
    runmeta.start(run_dir, ARGS, MODELS, {"topic": "A"})
    assert "UNKNOWN CONFIG" in capsys.readouterr().err
    meta = json.loads((run_dir / "run.json").read_text())
    assert meta["config"] == {"topic": "A"} and meta["config_recorded_after_stage_files"] is True
    runmeta.start(run_dir, ARGS, MODELS, {"topic": "A"})
    assert capsys.readouterr().err == ""  # said once, when it was recorded


# ---- metadata must never cost a paid reply or crash on a damaged file


def test_record_survives_a_write_error(run_dir, capsys):
    runmeta.start(run_dir, ARGS, MODELS)
    (run_dir / "usage.jsonl").mkdir()  # opening it for append now raises OSError
    (run_dir / "log.md").mkdir()  # and so does the log the warning would go to
    runmeta.record("model-a", RESPONSE)
    runmeta.log_total()
    assert "could not write" in capsys.readouterr().err


@pytest.mark.parametrize("damaged", ['{"run_id": "t1", "conf', "[]", ""])
def test_damaged_run_json_warns_and_is_kept(run_dir, capsys, damaged):
    (run_dir / "run.json").write_text(damaged)
    runmeta.start(run_dir, ARGS, MODELS, {"topic": "A"})
    assert "UNREADABLE" in capsys.readouterr().err
    assert json.loads((run_dir / "run.json").read_text())["config"] == {"topic": "A"}
    (kept,) = run_dir.glob("run.json.corrupt*")
    assert kept.read_text() == damaged


def test_run_json_is_replaced_atomically(run_dir, monkeypatch):
    """A failure while saving must leave the previous run.json whole."""
    runmeta.start(run_dir, ARGS, MODELS, {"topic": "A"})
    before = (run_dir / "run.json").read_text()

    def fail(*a, **k):
        raise OSError("disk full")

    monkeypatch.setattr(runmeta.os, "replace", fail)
    with pytest.raises(OSError):
        runmeta.start(run_dir, ARGS, MODELS, {"topic": "A"})
    assert (run_dir / "run.json").read_text() == before


def test_truncated_usage_line_is_skipped_with_a_warning(run_dir, capsys):
    (run_dir / "usage.jsonl").write_text('{"input_tokens": 7}\n{"input_tok')  # killed mid-write
    runmeta.start(run_dir, ARGS, MODELS)
    runmeta.record("model-a", RESPONSE)
    runmeta.log_total()
    assert "unreadable line" in capsys.readouterr().err
    assert "run total: 2 calls, in=107" in (run_dir / "log.md").read_text()
