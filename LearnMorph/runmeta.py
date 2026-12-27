"""Run metadata shared by the pipeline scripts.

runs/<id>/run.json     config of the first invocation, plus one entry per invocation
                       (script, argv, parsed args, model ids, start time).
runs/<id>/usage.jsonl  one line per Anthropic API call: the `usage` object the API returned, the model
                       requested and the model id the API resolved it to. Responses served from
                       LM_CACHE_DIR make no call and are not listed.
A token total is written to runs/<id>/log.md when the process exits.

Resuming a run reuses its cached stage files, so a config or model change between invocations is
reported loudly: the old files were not produced by what is now being asked for. So is resuming stage
files whose config was never saved.

Bookkeeping never costs a paid reply: a failed write is a warning, and a damaged run.json is kept as
run.json.corrupt-<n> rather than overwritten.
"""

import atexit
import json
import os
import sys
import time
from pathlib import Path

TOKEN_KEYS = ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
_state = {"dir": None, "script": None, "rows": []}


def api_key():
    """Checked at the first API call, not at import, so modules and tests import without a key."""
    return os.environ.get("ANTHROPIC_API_KEY") or sys.exit("ANTHROPIC_API_KEY not set")


def _now():
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def _log(msg):
    line = f"- {time.strftime('%H:%M:%S')} {msg}"
    print(line, flush=True)
    try:
        with open(_state["dir"] / "log.md", "a") as f:
            f.write(line + "\n")
    except OSError as e:
        print(f"runmeta: could not write log.md: {e}", file=sys.stderr)


def _warn(lines):
    bar = "!" * 100
    print("\n".join(["", bar, *lines, bar, ""]), file=sys.stderr, flush=True)
    _log("WARNING " + " | ".join(lines))


def _load(f):
    """The saved run.json, or None if there is none. A damaged one is moved aside and reported."""
    if not f.exists():
        return None
    try:
        meta = json.loads(f.read_text())
        if isinstance(meta, dict) and isinstance(meta.get("invocations"), list) and "config" in meta:
            return meta
        reason = "it is not a run record"
    except ValueError as e:  # truncated or garbled
        reason = str(e)
    kept = f.with_name(f"{f.name}.corrupt-{time.time_ns()}")
    f.rename(kept)
    _warn([f"UNREADABLE {f}: {reason}", f"Kept as {kept.name}; starting a new record. The config it held is not checked."])
    return None


def _save(f, meta):
    """Temp file + rename, so a kill mid-write cannot leave half a run.json."""
    tmp = f.with_name(f"{f.name}.{os.getpid()}.tmp")
    try:
        tmp.write_text(json.dumps(meta, indent=2, ensure_ascii=False, default=str))
        os.replace(tmp, f)
    finally:
        tmp.unlink(missing_ok=True)


def _end_partial_line(f):
    """A run killed mid-append leaves no newline; the next row must not be glued onto the fragment."""
    try:
        if f.is_file() and f.stat().st_size and not f.read_bytes().endswith(b"\n"):
            with open(f, "a") as out:
                out.write("\n")
    except OSError as e:
        _warn([f"could not repair {f}: {e}"])


def start(run_dir, args, models, config=None):
    """Call once from main() after the run directory exists. Writes or extends run.json."""
    run_dir = Path(run_dir)
    script = Path(sys.argv[0]).name
    _state.update(dir=run_dir, script=script, rows=[])
    f = run_dir / "run.json"
    saved_meta = _load(f)
    meta = saved_meta or {"run_id": run_dir.name, "created_at": _now(), "config": None, "invocations": []}
    _end_partial_line(run_dir / "usage.jsonl")
    has_stage_files = any(p.is_dir() for p in run_dir.iterdir())  # every stage writes into a subfolder
    if has_stage_files and meta["config"] is None and (config is not None or saved_meta is None):
        if config is not None:
            meta["config_recorded_after_stage_files"] = True
        _warn([f"RESUMING {run_dir} WITH AN UNKNOWN CONFIG: it has stage files but no saved config.",
               "They may not have been produced by the config or models used now, and are reused as they are.",
               "Use a new --run id if that is not what you want."])
    entry = {"script": script, "started_at": _now(), "argv": sys.argv[1:],
             "args": dict(vars(args)), "models": models}
    if config is not None and meta["config"] is None:
        meta["config"] = config
    elif config is not None and config != meta["config"]:
        saved = meta["config"]
        keys = sorted(k for k in set(saved) | set(config) if saved.get(k) != config.get(k))
        entry["config"] = config  # what this invocation actually ran with; run.json keeps the original
        entry["config_keys_changed"] = keys
        _warn([f"RESUMING {run_dir} WITH A DIFFERENT CONFIG than the one saved in {f}.",
               *[f"  {k}: {json.dumps(saved.get(k))[:200]}  ->  {json.dumps(config.get(k))[:200]}" for k in keys],
               "Stage files already in this run were produced with the saved config and are reused as they are.",
               "Use a new --run id, or delete the stale stage files, if that is not what you want."])
    prev = next((i for i in reversed(meta["invocations"]) if i["script"] == script), None)
    if prev and prev["models"] != models:
        _warn([f"RESUMING {run_dir} WITH DIFFERENT MODELS than the last {script} invocation.",
               f"  {json.dumps(prev['models'])}  ->  {json.dumps(models)}",
               "Stage files already in this run came from the earlier models and are reused as they are."])
    meta["invocations"].append(entry)
    _save(f, meta)
    atexit.unregister(log_total)  # start() may run more than once in one process (tests)
    atexit.register(log_total)


def record(requested_model, response):
    """Append one Messages API response's token usage to usage.jsonl. No-op outside a run (eval scripts)."""
    if _state["dir"] is None:
        return
    row = {"ts": _now(), "script": _state["script"], "model_requested": requested_model,
           "model": response.get("model"), "stop_reason": response.get("stop_reason"),
           **(response.get("usage") or {})}
    _state["rows"].append(row)
    try:
        with open(_state["dir"] / "usage.jsonl", "a") as f:
            f.write(json.dumps(row) + "\n")
    except OSError as e:  # the API call is already paid for: keep the reply
        _warn([f"could not write token usage to {_state['dir'] / 'usage.jsonl'}: {e}", f"  row: {json.dumps(row)}"])


def totals(rows):
    return {"calls": len(rows), **{k: sum(int(r.get(k) or 0) for r in rows) for k in TOKEN_KEYS}}


def _read_rows(f):
    """Rows of usage.jsonl; unreadable lines are reported and left out of the total."""
    try:
        lines = f.read_text(errors="replace").splitlines() if f.is_file() else []
    except OSError as e:
        _warn([f"could not read {f}: {e}"])
        return []
    rows, bad = [], 0
    for line in filter(str.strip, lines):
        try:
            row = json.loads(line)
        except ValueError:
            row = None
        if isinstance(row, dict):
            rows.append(row)
        else:
            bad += 1
    if bad:
        _warn([f"skipped {bad} unreadable line(s) in {f}; the run total leaves them out."])
    return rows


def _fmt(t):
    return (f"{t['calls']} calls, in={t['input_tokens']:,} out={t['output_tokens']:,} "
            f"cache_write={t['cache_creation_input_tokens']:,} cache_read={t['cache_read_input_tokens']:,}")


def log_total():
    """Token totals for this invocation (per model) and for the whole run so far."""
    if _state["dir"] is None:
        return
    mine = _state["rows"]
    every = _read_rows(_state["dir"] / "usage.jsonl")
    by_model = {m: totals([r for r in mine if r["model_requested"] == m])
                for m in dict.fromkeys(r["model_requested"] for r in mine)}
    _log(f"[usage] this invocation: {_fmt(totals(mine))}"
         + "".join(f"; {m}: {_fmt(t)}" for m, t in by_model.items())
         + f" || run total: {_fmt(totals(every))}")
