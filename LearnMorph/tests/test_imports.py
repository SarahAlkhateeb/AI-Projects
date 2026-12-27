"""Every pipeline script must import (and parse its CLI) with no API keys set and from any directory."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
KEYS = ("ANTHROPIC_API_KEY", "GOOGLE_API_KEY", "GEMINI_API_KEY", "ELEVENLABS_API_KEY", "HEYGEN_API_KEY",
        "PYTHONPATH")


def run_python(args, cwd):
    env = {k: v for k, v in os.environ.items() if k not in KEYS}
    return subprocess.run([sys.executable, *args], cwd=cwd, env=env, capture_output=True, text=True, timeout=120)


@pytest.mark.parametrize("script", ["learnmorph.py", "learnmorph_video.py", "learnmorph_avatar.py", "tts_vm.py",
                                    "eval/eval_style.py"])
def test_script_help_without_keys(script, tmp_path):
    """--help imports the whole module and builds the argument parser, then exits 0."""
    r = run_python([str(ROOT / script), "--help"], cwd=tmp_path)
    assert r.returncode == 0, r.stderr[-2000:]
    assert "usage:" in r.stdout


@pytest.mark.parametrize("module", ["learnmorph", "learnmorph_video", "style_traits", "runmeta"])
def test_module_imports_without_keys(module, tmp_path):
    r = run_python(["-c", f"import sys; sys.path.insert(0, {str(ROOT)!r}); import {module}"], cwd=tmp_path)
    assert r.returncode == 0, r.stderr[-2000:]


def test_key_is_checked_at_first_api_call(tmp_path):
    code = (f"import sys; sys.path.insert(0, {str(ROOT)!r}); import learnmorph\n"
            "learnmorph.llm('system', 'user')")
    r = run_python(["-c", code], cwd=tmp_path)
    assert r.returncode != 0
    assert "ANTHROPIC_API_KEY not set" in r.stderr


def test_luar_score_says_why_it_cannot_run(tmp_path):
    r = run_python([str(ROOT / "eval" / "luar_score.py")], cwd=tmp_path)
    assert r.returncode != 0
    assert "not runnable" in r.stderr
