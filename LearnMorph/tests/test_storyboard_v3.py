"""Storyboard stage: the checks that run before the layout gate. No API calls, no node."""
import json
import multiprocessing
from pathlib import Path

import pytest

import learnmorph_storyboard_v3 as sb

NARRATION = "So one becomes two, two become four, and all of them came from that one."
SCHEMA = {"type": "object", "properties": {
    "continues": {"type": "string"},
    "marks": {"type": "array", "default": [], "items": {"oneOf": [
        {"type": "object", "properties": {"id": {}, "kind": {"const": "text"}, "text": {}, "x": {}, "y": {}, "size": {"default": 56}}, "required": ["id", "kind", "text", "x", "y"]},
        {"type": "object", "properties": {"id": {}, "kind": {"const": "path"}, "d": {}}, "required": ["id", "kind", "d"]}]}},
    "states": {"type": "object", "additionalProperties": {"type": "object", "properties": {"x": {}}}}}}


PALETTE = [{"role": r, "hex": h} for r, h in (("ink", "#ffffff"), ("accent", "#eeeeee"), ("cool", "#0000ff"), ("warm", "#ff0000"), ("support", "#00ff00"), ("muted", "#888888"))]


@pytest.fixture(autouse=True)
def fixed_settings(monkeypatch):
    """The module reads these from the environment when it is imported; a test must not depend on the shell it runs in."""
    for k, v in {"WRITER": "claude-opus-5-6", "JUDGE": "claude-sonnet-5-6", "MAX_USD": 12.0, "MAX_TTS_USD": 2.0, "SMALL_OK": 1}.items():
        monkeypatch.setattr(sb, k, v)
    for k in ("LM_WRITER_MODEL", "LM_JUDGE_MODEL", "LM_WS8_MAX_USD", "LM_WS8_MAX_TTS_USD", "LM_WS8_SMALL_OK"):
        monkeypatch.delenv(k, raising=False)  # for processes a test starts
    monkeypatch.setattr(sb, "measure", lambda ls: None, raising=False)  # needs uv and a video


@pytest.fixture
def lesson(tmp_path, monkeypatch):
    return make_lesson_dir(tmp_path, monkeypatch, "drawn_live")


def make_lesson_dir(tmp_path, monkeypatch, mode, behaviour=None, **kw):
    prof = tmp_path / "profiles" / "t1"
    prof.mkdir(parents=True, exist_ok=True)
    m = {"median": 4.0, "range": [2.0, 8.0]}
    (prof / "style_pack.json").write_text(json.dumps({"build": {"new_elements_per_min": m, "element_build_s": m, "mode_evidence_measured": {"morphs_per_min": m}},
                                                      "canvas": {"pen_switches_per_min": m}, "rhythm": {"wpm": m}}))
    (prof / "renderer_pack.notes.md").write_text("x\n## What the renderer should do\n\n1. Draw it.\n2. No people.\n\nprose\n## Where\n3. not this\n")
    look = tmp_path / "look" / "style_packs" / "pack.json"
    look.parent.mkdir(parents=True, exist_ok=True)
    look.write_text(json.dumps({"canvas": {"background": "#000000", "palette": PALETTE}, "build": {"mode": mode}, "evidence": [{"video_id": "secret"}], "behaviour": behaviour or {}}))
    monkeypatch.setattr(sb, "ROOT", tmp_path)
    return sb.Lesson("r", "t1", "t1", "T", look, **kw)


def say(ls, sid, text, per_char=0.1):
    f = ls.root / "assets" / "audio" / f"{sid}.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"text": text, "duration_s": len(text) * per_char, "alignment": {"starts": [i * per_char for i in range(len(text))]}}))


def event(phrase, action="draw", target="t"):
    return {"anchor_phrase": phrase, "action": action, "target": target}


def test_anchor_must_be_verbatim_and_unique():
    ok = ["draw", "emphasize"]
    assert sb.check_anchors([event("one becomes two")], NARRATION, ok) == []
    assert "occurs 0 times" in sb.check_anchors([event("One becomes two")], NARRATION, ok)[0]
    assert "occurs 2 times" in sb.check_anchors([event("two")], "two and two", ok)[0]
    assert "not one of" in sb.check_anchors([event("one becomes two", "spin")], NARRATION, ok)[0]
    assert sb.check_anchors([{**event("one becomes two"), "delay": 1}], NARRATION, ok)


def test_unknown_props_are_rejected_at_every_level():
    good = {"marks": [{"id": "t", "kind": "text", "text": "a", "x": 1, "y": 2}], "states": {"s": {"x": 1}}}
    assert sb.unknown_props(good, SCHEMA) == []
    assert sb.unknown_props({**good, "speed": 2}, SCHEMA) == ["props.speed: unknown prop"]
    bad_mark = {"marks": [{"id": "t", "kind": "path", "d": "M 0 0", "glow": True}]}
    assert sb.unknown_props(bad_mark, SCHEMA) == ["props.marks[0].glow: unknown prop"]
    assert sb.unknown_props({"marks": [{"id": "t", "kind": "video"}]}, SCHEMA) == ['props.marks[0]: unknown kind "video"']
    assert sb.unknown_props({"states": {"s": {"y": 1}}}, SCHEMA) == ["props.states.s.y: unknown prop"]
    assert sb.unknown_props({"marks": [{"id": "t", "kind": "path"}]}, SCHEMA) == ['props.marks[0]: missing "d"']


def books(root, monkeypatch):
    def record(*a):
        with open(root / "usage.jsonl", "a") as f:
            f.write(json.dumps({"model_requested": sb.WRITER}) + "\n")
    monkeypatch.setattr(sb.runmeta, "record", record)


def test_reply_is_served_from_cache_on_resume(tmp_path, monkeypatch):
    books(tmp_path, monkeypatch)
    calls = []

    def send(payload):
        calls.append(payload)
        return {"content": [{"type": "text", "text": f"reply {len(calls)}"}], "stop_reason": "end_turn", "usage": {}}

    assert sb.ask(tmp_path, "s", "u", send=send) == "reply 1"
    assert sb.ask(tmp_path, "s", "u", send=send) == "reply 1"
    assert sb.ask(tmp_path, "s", "other", send=send) == "reply 2"
    assert len(calls) == 2


def test_unusable_reply_is_not_cached(tmp_path, monkeypatch):
    books(tmp_path, monkeypatch)
    cut = {"content": [{"type": "text", "text": "half"}], "stop_reason": "max_tokens", "usage": {}}
    with pytest.raises(RuntimeError, match="max_tokens"):
        sb.ask(tmp_path, "s", "u", send=lambda p: cut)
    assert not list(tmp_path.glob("cache/*"))


def test_stage_is_reused_only_while_its_inputs_are_the_same(tmp_path):
    f = tmp_path / "plan.json"
    assert sb.stage(f, "a", lambda: {"n": 1}) == {"n": 1}
    assert sb.stage(f, "a", lambda: pytest.fail("ran twice")) == {"n": 1}
    assert sb.stage(f, "b", lambda: {"n": 2}) == {"n": 2}


# ---- money
def test_spend_cap_counts_what_the_call_could_cost(tmp_path, monkeypatch):
    monkeypatch.setattr(sb, "MAX_USD", 0.3)  # a full-length reply alone could cost more
    with pytest.raises(SystemExit, match="spend cap"):
        sb.ask(tmp_path, "s", "u", send=lambda p: pytest.fail("called the API"))


def test_money_is_held_during_the_call_and_replaced_by_the_real_cost(tmp_path, monkeypatch):
    books(tmp_path, monkeypatch)
    during = []

    def send(payload):
        during.append(sum(json.loads((tmp_path / "spend.json").read_text())["held"].values()))
        return {"content": [{"type": "text", "text": "ok"}], "stop_reason": "end_turn", "usage": {}}

    sb.ask(tmp_path, "s", "u", send=send)
    assert during[0] >= sb.MAX_TOKENS * sb.PRICES[sb.WRITER][1] / 1e6
    assert json.loads((tmp_path / "spend.json").read_text())["held"] == {}


def held(root):
    return list(json.loads((root / "spend.json").read_text())["held"].values())


def test_every_attempt_that_may_be_billed_stays_on_the_books(tmp_path, monkeypatch):
    books(tmp_path, monkeypatch)
    monkeypatch.setattr(sb.time, "sleep", lambda s: None)
    fails = [sb.TryAgain("timed out", True), sb.TryAgain("busy", False), sb.TryAgain("cut off", True)]

    def send(payload):
        if fails:
            raise fails.pop(0)
        return {"content": [{"type": "text", "text": "ok"}], "stop_reason": "end_turn", "usage": {}}

    assert sb.ask(tmp_path, "s", "u", send=send) == "ok" and len(held(tmp_path)) == 2


def test_unwritten_cost_keeps_the_hold_and_stops(tmp_path, monkeypatch):
    monkeypatch.setattr(sb.runmeta, "record", lambda *a: None)
    with pytest.raises(SystemExit, match="could not be written"):
        sb.ask(tmp_path, "s", "u", send=lambda p: {"content": [{"type": "text", "text": "ok"}], "stop_reason": "end_turn", "usage": {}})
    assert len(held(tmp_path)) == 1 and not list(tmp_path.glob("cache/*"))


def _hold_many(root, got):
    for _ in range(10):
        try:
            sb.hold(root, 1.0)
            got.put(1)
        except SystemExit:
            pass


def test_two_processes_share_one_cap(tmp_path):
    ctx = multiprocessing.get_context("spawn")
    got = ctx.Queue()
    ps = [ctx.Process(target=_hold_many, args=(tmp_path, got)) for _ in range(2)]
    for p in ps:
        p.start()
    for p in ps:
        p.join()
    assert sum(json.loads((tmp_path / "spend.json").read_text())["held"].values()) == int(sb.MAX_USD) < 20


def test_voice_has_its_own_cap(lesson, monkeypatch):
    monkeypatch.setattr(sb, "node", lambda *a, **k: pytest.fail("called the voice"))
    monkeypatch.setattr(sb, "MAX_TTS_USD", 0.001)
    with pytest.raises(SystemExit, match="voice cap"):
        sb.stage_tts(lesson, {"scenes": [{"id": "x", "narration": "word " * 100}]})


def test_refused_recording_is_not_charged(lesson, monkeypatch):
    def node(*a, **k):
        say(lesson, "x", "one")
        raise RuntimeError("quota")
    monkeypatch.setattr(sb, "node", node)
    with pytest.raises(RuntimeError):
        sb.stage_tts(lesson, {"scenes": [{"id": "x", "narration": "one"}, {"id": "y", "narration": "three"}]})
    assert json.loads((lesson.root / "spend.json").read_text())["tts_chars"] == 3


def test_draft_audio_is_always_replaced(lesson):
    say(lesson, "x", "one")
    f = lesson.root / "assets" / "audio" / "x.json"
    assert sb.tts_needed(lesson, [{"id": "x", "narration": "one"}]) == 0
    f.write_text(json.dumps({**json.loads(f.read_text()), "voice_id": sb.DRAFT}))
    assert sb.tts_needed(lesson, [{"id": "x", "narration": "one"}]) == 3


def test_voice_characters_are_counted_only_for_new_audio(lesson, monkeypatch):
    monkeypatch.setattr(sb, "node", lambda *a, **k: say(lesson, "y", "12345") or type("R", (), {"stdout": "done"}))
    say(lesson, "x", "already said")
    sb.stage_tts(lesson, {"scenes": [{"id": "x", "narration": "already said"}, {"id": "y", "narration": "12345"}]})
    assert json.loads((lesson.root / "spend.json").read_text())["tts_chars"] == 5


SVG = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 300">{}</svg>'


@pytest.mark.parametrize("body", [
    "<script>1</script>", '<image href="http://x.test/a.png"/>', '<path d="M 0 0" onclick="x()"/>', "<text>hi</text>",
    '<use href="#a"/>', '<rect fill="url(http://x.test/a)"/>', "<style>a{}</style>", "<foreignObject/>", '<path d="M 0 0"><animate/></path>',
])
def test_svg_with_script_reference_or_text_is_rejected(body):
    assert sb.check_svg(SVG.format(body))


def test_svg_viewbox_and_parsing():
    good = SVG.format('<defs><linearGradient id="g"><stop offset="0"/></linearGradient></defs><path d="M 0 0 L 9 9" fill="url(#g)"/>')
    assert sb.check_svg(good) == []
    assert sb.check_svg(good, (400, 300)) == []
    assert sb.check_svg(good, (300, 300))
    assert sb.check_svg(good.replace("0 0 400 300", "0 0 4 99999"))
    assert sb.check_svg("<svg><path></svg>")
    assert sb.check_svg("<!DOCTYPE svg>" + good)


def test_strokes_must_be_absolute_and_inside_the_box():
    def one(d):
        s = {"d": d, "color": "ink", "width": 8}
        return sb.check_strokes({"strokes": [s, s, s]}, (100, 100))
    assert one("M 10 10 C 20 20 30 30 40 40 Z") == []
    assert one("M 10 10 l 5 5")
    assert one("M 10 10 L 500 10")
    assert one("M 10 10 C 20 20 30 30")


def test_sketch_expands_to_plain_path_marks():
    sk = {"box": [100, 100], "strokes": [{"d": "M 0 10 L 100 50", "color": "ink", "width": 8}, {"d": "M 5 5 L 6 6", "color": "ink", "width": 8},
                                        {"d": "M 1 1 L 2 2", "color": "warm", "width": 8}]}
    marks = [{"id": "kid", "kind": "sketch", "name": "child", "x": 200, "y": 300, "w": 50}, {"id": "t", "kind": "text", "text": "a", "x": 0, "y": 0, "on": ["kid"]}]
    out, ev, _ = sb.expand_sketches(marks, [event("one becomes two", target="kid")], {"child": sk})
    assert [m["id"] for m in out] == ["kid_1", "kid_2", "t"]
    assert out[0]["d"].startswith("M 200.0 305.0 L 250.0 325.0 M 202.5 302.5")
    assert [e["target"] for e in ev] == ["kid_1", "kid_2"] and out[2]["on"] == ["kid_1", "kid_2"]
    flipped = sb.expand_sketches([{**marks[0], "flip": True}], [], {"child": sk})[0]
    assert flipped[0]["d"].startswith("M 250.0 305.0 L 200.0 325.0")
    with pytest.raises(ValueError):
        sb.expand_sketches([{**marks[0], "spin": 1}], [], {"child": sk})


def test_first_drawing_is_split_without_changing_the_line():
    m = {"id": "a", "kind": "path", "d": "M 0 0 L 300 0 L 300 300 L 0 300 Z", "color": "ink"}
    t = {"id": "t", "kind": "text", "on": ["a"]}
    marks, ev = sb.split_opening([m, t], [event("x y", target="a"), event("z", "emphasize", "a")])
    assert [q["d"] for q in marks[:2]] == ["M 0 0 L 300 0", "M 300 0 L 300 300 L 0 300 L 0 0"]
    assert [e["target"] for e in ev] == ["a_a", "a_b"] * 2 and marks[2]["on"] == ["a_a", "a_b"]
    assert sum(sb.line_length(q["d"]) for q in marks[:2]) == sb.line_length(m["d"])
    small = [{**m, "d": "M 0 0 L 9 9"}]
    assert sb.split_opening(small, [event("x", target="a")])[0] == small


def test_mirrored_picture_is_still_a_valid_picture():
    assert sb.check_svg(sb.mirror_svg(SVG.format('<path d="M 0 0 L 9 9"/>')), (400, 300)) == []


def test_phrase_at_is_unique_and_starts_on_the_spoken_word():
    text = "a b c a b d e"
    starts = [i / 2 for i in range(len(text))]
    assert sb.phrase_at(text, starts, 3.2) == "a b d"


def test_factual_edit_must_match_exactly_once():
    assert sb.apply_edits("a b c", [{"quote": "b", "replacement": "d"}])[0] == "a d c"
    with pytest.raises(ValueError):
        sb.apply_edits("a b b", [{"quote": "b", "replacement": "d"}])


def test_still_stretch_is_found():
    sc = {"cp": None, "speech": [0, 300], "events": [{"action": "emphasize", "target": "a", "frame": 200}], "marks": [{"start": 10, "dur": 20}]}
    assert sb.still_gaps(sc) == [(1.0, 6.7)]


# ---- style from measurements
def test_look_drops_source_ids_and_takes_another_canvas(tmp_path, monkeypatch):
    other = tmp_path / "paper.json"
    other.write_text(json.dumps({"canvas": {"background": "#fafafa", "palette": PALETTE}}))
    ls = make_lesson_dir(tmp_path, monkeypatch, "drawn_live", {"pointer": {"moving_share": 0.8}}, canvas=other)
    assert ls.look["evidence"] == [] and ls.look["canvas"]["background"] == "#fafafa" and ls.pointer
    assert "t1" not in ls.pack and (ls.root / ls.pack).resolve() == ls.out.resolve()


def test_wanted_follows_the_measured_range(lesson):
    assert sb.wanted(lesson, 60) == (2, 4, 8)
    assert sb.wanted(lesson, 15) == (1, 1, 2)


def test_teacher_notes_are_only_the_numbered_habits(lesson):
    assert sb.teacher_notes("t1") == "1. Draw it.\n2. No people."


def mark(i, start, box=(100, 100, 1700, 900), **kw):
    return {"id": i, "kind": "path", "start": start, "dur": 30, "erase": None, "carried": False, "box": list(box), "len": 500, "color": "ink", **kw}


def timeline(marks, secs=15, events=None, **kw):
    return {"id": "s", "cp": None, "speech": [0, secs * 30], "duration": secs * 30, "marks": marks,
            "events": events or [{"action": "draw", "target": m["id"], "frame": m["start"]} for m in marks], **kw}


def test_scene_with_too_many_things_or_too_much_line_is_flagged(tmp_path, monkeypatch):
    ls = make_lesson_dir(tmp_path, monkeypatch, "drawn_live", {"pointer": {"moving_share": 0.8}, "hand": {"px_per_s": 400}})
    want = sb.wanted(ls, 15)
    assert sb.scene_checks(ls, timeline([mark("a", 0)]), want) == []  # a long quiet stretch is fine: the pen tip keeps moving
    assert "separate moments" in sb.scene_checks(ls, timeline([mark(f"m{i}", i * 90) for i in range(4)]), want)[0]
    assert "px of line to draw" in sb.scene_checks(ls, timeline([mark("a", 0, len=20000)]), want)[0]
    assert "separate drawings and words" in " ".join(sb.scene_checks(ls, timeline([mark(f"m{c}", 0) for c in "abcdefgh"]), want))
    assert "small strokes" in sb.scene_checks(ls, timeline([mark("a", 0, (100, 100, 200, 200))]), want)[0]


def test_thing_begun_long_after_its_phrase_is_a_defect():
    sc = timeline([mark("a", 0), mark("b", 120)], events=[{"action": "draw", "target": i, "frame": 0} for i in "ab"])
    assert len(sb.late_strokes(sc)) == 1 and "starts b 4.0 s after" in sb.late_strokes(sc)[0]


def test_gate_failures_are_told_once_each():
    fs = [{"scene": "s1", "check": "overlap", "frame": f, "detail": f'"\u25b2" ({i}) overlaps block'} for i in range(9) for f in (30, 60)] + [{"scene": "s0", "check": "thin", "frame": 1, "detail": "x"}]
    got = [t for _, t in sb.gate_issues(fs, "s1")]
    assert len(got) == 4 and "and 5 more" in got[-1] and "own `label`" in got[-1]
    assert "0.48 of" in sb.gate_issues([{"scene": "s1", "check": "overflow", "frame": 1, "detail": '"\u25b2" (a_label) does not fit'}], "s1")[0][1]


def test_pen_colour_too_pale_when_dimmed_is_deepened_and_others_are_left():
    look = {"canvas": {"background": "#F6EEDC", "palette": [{"role": "ink", "hex": "#22252E"}, {"role": "cool", "hex": "#14589C"}]}}
    changed = sb.deepen(look)
    ink, cool = [c["hex"] for c in look["canvas"]["palette"]]
    assert ink == "#22252E" and list(changed) == ["cool"] and cool != "#14589C"
    assert sb.contrast(sb.blend(cool, "#F6EEDC", 0.83), "#F6EEDC") >= 4.6
    assert abs(sb.contrast("#000000", "#ffffff") - 21) < 0.01


def test_new_question_picture_does_not_redo_the_scenes():
    pics = {"a": {"use": "board", "strokes": [1]}, "q": {"use": "question", "strokes": [2]}}
    k = sb.scene_key("s", "u", pics)
    assert sb.scene_key("s", "u", {**pics, "q": {"use": "question", "strokes": [3]}}) == k
    assert sb.scene_key("s", "u", {**pics, "a": {"use": "board", "strokes": [3]}}) != k


def test_remark_on_the_whole_lesson_is_repeated_in_every_round(scenes):
    scenes([[]])
    _, _, prompts = scenes([[(3, "too many things")], []], {"s1": ["the virus is missing"]})
    assert len(prompts) == 2 and "the virus is missing" in prompts[1] and "too many things" in prompts[1]


def test_unfinished_lesson_does_not_claim_zero_defects(lesson):
    facts = {"edits": [], "smoothed": [], "characters": {}}
    lesson.out.mkdir(parents=True, exist_ok=True)
    for edited, has in ((None, False), ([], True)):
        sb.write_changes(lesson, facts, {"path": "x.md", "model": "m"}, [], edited, [])
        t = (lesson.out / "CHANGES.md").read_text()
        assert ("Unresolved defects: 0" in t) == has and ("Not finished" in t) != has


def test_flowing_dots_keep_a_prepared_look_alive():
    known = {"s1": {"id": "s1", "parts": {}, "links": {"l": {"speed": 90, "opacity": 1}}}}
    sc = timeline([], events=[{"action": "morph", "target": "s1", "frame": 0}], known=known, start_state=None)
    assert sb.still_gaps(sc) == []
    known["s1"]["links"]["l"]["speed"] = 0
    assert sb.still_gaps(sc)


def test_missing_and_late_things_are_serious():
    def n(said, cue, right=True, n=0):
        return [{"n": n, "thing": "dog", "said_s": said, "cue": cue, "right": right}]
    cues = [1.0, 7.9, 8.1]
    assert sb.late_things(n(5, 0), cues) == [] and sb.late_things(n(5, 2), cues) == []
    assert "never appears" in sb.late_things(n(5, -1), cues)[0]
    assert "only at 8.1 s" in sb.late_things(n(5, 3), cues)[0]  # exact: 3.1 s late, whatever the frames showed
    assert "does not fit" in sb.late_things(n(5, 1, False), cues)[0]
    assert "did not report it" in sb.late_things(n(5, 1), cues, [(1, "cat", 2.0)])[0]
    assert "only at" in sb.late_things(n(99, 3, n=1), cues, [(1, "dog", 5.0)])[0]  # the time it is said comes from the voice, not the viewer


MUST_ITEM = {"thing": "year", "words": "In 1846", "how": "written", "write": "1846", "because": "", "subject": True}


def test_every_number_and_the_subject_must_be_accounted_for():
    plan = {"scenes": [{"narration": "In 1846 the fleet of twenty ships left.", "checkpoint": None}]}
    assert [w for _, _, w in sb.numbers_in(plan["scenes"][0]["narration"])] == ["1846", "twenty"] and sb.numbers_in("That one is the first.") == []
    ships = {**MUST_ITEM, "thing": "ships", "words": "twenty ships", "how": "skip", "subject": False}

    def check(*items):
        return " ".join(sb.check_must({"scenes": [{"scene": 1, "items": list(items)}]}, plan))
    assert "'twenty'" in check(MUST_ITEM) and "without a reason" in check(MUST_ITEM, ships)
    assert check(MUST_ITEM, {**ships, "because": "only an aside"}) == ""
    assert "subject" in check({**MUST_ITEM, "subject": False}, {**ships, "because": "x"})


def test_number_said_and_not_written_in_time_is_serious_even_if_no_viewer_says_so(lesson):
    text = "In 1846 it began."
    say(lesson, "s1", text)
    sc = {"id": "s1", "props": {}, "narration": text}

    def late(start, text="1846", **kw):
        return sb.unwritten(lesson, sc, timeline([mark("t", start, kind="text", text=text, **kw)]), [MUST_ITEM])
    assert late(60) == [] and "only at 5.0 s" in late(150)[0]
    assert "never is" in late(0, "1864")[0] and "never is" in late(0, "18460")[0]
    parts = {**sc, "props": {"states": [{"id": "a", "parts": {"p": {"label": "1846"}}}]}}
    assert sb.unwritten(lesson, parts, timeline([], events=[{"action": "morph", "target": "a", "frame": 30}]), [MUST_ITEM]) == []
    before = timeline([], events=[{"action": "emphasize", "target": "p", "frame": 9}], known={"z": {"parts": {"p": {"label": "1846"}}}}, start_state="z")
    assert sb.unwritten(lesson, sc, before, [MUST_ITEM]) == []  # carried over from the scene before
    two = {**MUST_ITEM, "words": "1846 it began", "write": "1846, began"}
    apart = [mark("a", 20, kind="text", text="1846"), mark("b", 60, kind="text", text="began")]
    assert sb.unwritten(lesson, sc, timeline(apart), [two]) == [] and sb.unwritten(lesson, sc, timeline(apart[:1]), [two]) != []
    assert sb.plain("Twenty doublings, 1,000") == "20 doublings 1000"


def test_a_label_counts_only_while_it_can_be_read(lesson):
    text = "It began in the harbour, long ago, in 1846."
    say(lesson, "s1", text)  # 1846 is said at 3.8 s
    item = {**MUST_ITEM, "words": "in 1846"}
    has, bare = {"parts": {"p": {"label": "1846"}}}, {"parts": {"p": {}}}
    sc = {"id": "s1", "narration": text, "props": {"states": []}}

    def tl(*steps):
        return timeline([], events=[{"action": "morph", "target": n, "frame": f} for f, n in steps], known={"has": has, "bare": bare, "gone": {"parts": {}}, "dim": {"parts": {"p": {"label": "1846", "opacity": 0.1}}}}, start_state="bare")
    for end in ("bare", "gone", "dim"):
        assert "was gone at 1.0 s" in sb.unwritten(lesson, sc, tl((0, "has"), (30, end)), [item])[0], end
    assert sb.unwritten(lesson, sc, tl((0, "has"), (150, "gone")), [item]) == []
    assert sb.unwritten(lesson, sc, tl((0, "has"), (30, "gone"), (150, "has")), [item]) == []  # back in time
    assert "only at 8.0 s" in sb.unwritten(lesson, sc, tl((0, "has"), (30, "gone"), (240, "has")), [item])[0]
    wiped = timeline([mark("t", 0, kind="text", text="1846", erase=60)])
    assert "was gone at 2.0 s" in sb.unwritten(lesson, sc, wiped, [item])[0]


def test_a_word_written_long_before_it_is_said_is_a_small_fault(lesson):
    text = "It began in the harbour, long ago, in 1846."
    say(lesson, "s1", text)
    item, sc = {**MUST_ITEM, "words": "in 1846"}, {"id": "s1", "narration": text, "props": {}}

    def early(start, **kw):
        return sb.early_texts(lesson, sc, timeline([mark("t", start, kind="text", text="1846", **kw)]), [item])
    assert "written at 0.3 s but first said at 3.8 s" in early(10)[0]
    assert early(60) == [] and early(200) == [] and early(0, carried=True) == []  # within 2 s; late is another check; it stood there before
    twice = {**sc, "narration": "In 1846 it began, and in 1846"}
    say(lesson, "s1", twice["narration"])
    assert sb.early_texts(lesson, twice, timeline([mark("t", 9, kind="text", text="1846")]), [{**item, "words": "and in 1846"}]) == []


@pytest.mark.parametrize(("said", "written"), [
    ("sixty-five years", "65 years"), ("Sixty five", "65"), ("two hundred and five", "205"), ("one hundred twenty", "120"), ("a million", "1,000,000"), ("2.5 million", "2,500,000"),
    ("eight thousand two hundred", "8,200"), ("half", "0.5"), ("half", "½"), ("half a dozen", "6"), ("two dozen", "24"), ("a dozen", "12"), ("twice", "2"), ("that one", "that 1"),
    ("between two hundred and five hundred", "between 200 and 500"), ("two, four", "2 4"), ("one, two and three", "1 2 and 3"), ("a dog", "a dog")])
def test_spoken_numbers_match_written_ones(said, written):
    assert sb.plain(said) == sb.plain(written)


def test_only_a_bare_one_needs_no_place_on_screen():
    def found(t):
        return [w for _, _, w in sb.numbers_in(t)]
    assert found("Sixty-five of them, twice, half a dozen, a million") == ["Sixty-five", "twice", "half a dozen", "a million"]
    assert found("that one, and one hundred") == ["one hundred"]


# ---- drawing pace, off unless asked for
def test_pen_time_is_counted_per_phrase_and_per_scene(tmp_path, monkeypatch):
    ls = make_lesson_dir(tmp_path, monkeypatch, "drawn_live", {"hand": {"px_per_s": 400}})
    text = "First comes a line, then nothing at all."
    say(ls, "s", text)
    marks = [mark("a_1", 0, dur=60), mark("a_2", 60, dur=90), mark("b", 150, dur=30), mark("old", 0, dur=300, carried=True)]
    tl = timeline(marks, 10, [{"action": "draw", "target": x, "frame": 0} for x in ("a_1", "a_2")] + [{"action": "draw", "target": "b", "frame": 75}])
    got = sb.pace(ls, text, tl)
    assert (got["marks"], got["pen_down_s"], got["share"], got["longest_rest_s"]) == (3, 6.0, 0.6, 4.0)
    assert [(p["pen_s"], p["things"]) for p in got["phrases"]] == [(5.0, 1), (1.0, 1)]  # a_2 is drawn late but belongs to the first phrase
    assert "5.0 s on the phrase" in sb.pace_issues(ls, got)[0] and "60% of the scene" in sb.pace_issues(ls, got)[1]
    assert sb.pace_issues(ls, sb.pace(ls, text, timeline([mark("b", 0)], 10))) == []


def test_pace_checks_are_off_unless_asked_for(lesson, monkeypatch):
    say(lesson, "s1", NARRATION)
    monkeypatch.setattr(sb, "unwritable", lambda t: [])
    monkeypatch.setattr(sb, "tool", lambda *a: {"issues": [], "scenes": [{**timeline([mark("t", 0, dur=400)]), "id": "s1"}]})
    monkeypatch.setattr(sb, "scene_checks", lambda *a: [])
    monkeypatch.setattr(sb, "judge_scene", lambda *a: [])
    monkeypatch.setattr(sb, "node", lambda ls, script, *a, **k: sb.jdump(lesson.root / a[3] / "gate_report.json", {"exports": [{"failures": []}]}))
    sch = {"props": {"draw_board": SCHEMA}, "actions": {"draw_board": ["draw"]}}
    s = {"id": "s1", "purpose": "p", "idea": "i", "narration": NARRATION, "continues": None, "want": (1, 1, 2)}

    def pen():
        return [w for w, i in sb.try_scene(lesson, sch, {}, [], s, json.dumps(RAW))[1] if "the pen" in i]
    assert pen() == []
    lesson.pace = True
    assert pen() == [sb.SERIOUS, sb.SERIOUS]


def test_changed_checks_check_saved_scenes_again(scenes, monkeypatch):
    scenes([[]])
    monkeypatch.setattr(sb, "checks_version", lambda *a: "new")
    done, _, prompts = scenes([[(3, "small and known")]])
    assert prompts == [] and done[0]["raw"] == "raw1"
    monkeypatch.setattr(sb, "checks_version", lambda *a: "newer")
    _, defects, prompts = scenes([[(sb.SERIOUS, "1846 is never written")], []])
    assert len(prompts) == 1 and "1846 is never written" in prompts[0] and defects == []


def test_saved_judgements_are_trusted_only_when_asked_and_the_reports_say_so(scenes, lesson, monkeypatch):
    scenes([[]])
    monkeypatch.setattr(sb, "checks_version", lambda *a: "newer")
    lesson.trust = "only a font changed"
    _, defects, prompts = scenes([])
    assert prompts == [] and defects == []
    assert lesson.process["trusted_saved_judgements"] == {"why": "only a font changed", "scenes": ["s1"]}
    sb.report_defects(lesson, [])
    assert json.loads((lesson.out / "gate_report.json").read_text())["how_checked"]["trusted_saved_judgements"]["why"] == "only a font changed"
    assert "only a font changed. Scenes: s1" in changes(lesson, [])
    lesson.trust = ""
    scenes([[]])
    assert "trusted_saved_judgements" not in lesson.process  # it did not become a fresh verdict in the meantime


def changes(ls, weak):
    sb.write_changes(ls, {"edits": [], "smoothed": [], "characters": []}, {"path": "x", "model": "m"}, [], [], [], weak)
    return (ls.out / "CHANGES.md").read_text()


def test_checks_version_follows_the_checks_and_the_renderer(tmp_path, monkeypatch):
    for n in ("src/v3/a.tsx", "src/templates/b.tsx", "src/motion.ts", "scripts/lib.ts", "scripts/gate.ts"):
        (tmp_path / n).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / n).write_text("x")
    monkeypatch.setattr(sb, "REMOTION", tmp_path)
    first = sb.checks_version()
    assert first == sb.checks_version() != sb.checks_version(pace=True)
    for n in ("src/v3/a.tsx", "src/motion.ts", "scripts/lib.ts"):
        before = sb.checks_version()
        (tmp_path / n).write_text("y")
        assert sb.checks_version() != before, n
    before = sb.checks_version()
    monkeypatch.setattr(sb, "LATE_S", 9.0)
    assert sb.checks_version() != before
    used = sb.check_sources("try_scene", "rank", "TOOL_TS")
    assert {"unwritten", "written_words", "shown_texts", "plain", "number_at", "scene_checks", "late_strokes", "early_texts", "judge_scene", "late_things", "cue_list", "JUDGE_SYSTEM", "gate_issues", "SERIOUS"} <= set(used)
    source = sb.inspect.getsource
    monkeypatch.setattr(sb.inspect, "getsource", lambda f: source(f).replace("LATE_S", "99") if f is sb.unwritten else source(f))
    assert sb.check_sources("try_scene")["unwritten"] != used["unwritten"]


def test_small_faults_left_open_are_told(scenes, lesson):
    done, _, _ = scenes([[(3, "too many things"), (1, "arrow is short")]] * 3)
    found = [{"scene": "s1", "what": "cells differ", "serious": False}, {"scene": "s1", "what": "wrong", "serious": True}]
    sb.jdump(lesson.state / "last_look.json", {"at": sb.fingerprints(lesson, done), "found": found})
    plan = {"scenes": [{"id": "s1", "checkpoint": None}], "remarks": [{"scene": 1, "problem": "p", "fix": "f", "serious": False}]}
    weak = sb.weak_points(lesson, plan, done)
    assert [w["stage"] for w in weak] == ["measured style", "scenes", "whole lesson"]
    facts = {"edits": [], "smoothed": [], "characters": []}
    sb.jdump(lesson.root / "manual_changes.json", {lesson.state.name: ["one more look"]})
    sb.write_changes(lesson, facts, {"path": "x", "model": "m"}, [], [], [], weak, {"s1": [{**MUST_ITEM, "how": "skip", "because": "said twice"}]})
    t = (lesson.out / "CHANGES.md").read_text()
    assert all(x in t for x in ("too many things", "cells differ", "one more look", "said twice", "JSON only", "left open: 3.", "passed to the scene writer: 1.", "p Suggested: f"))


def test_remarks_of_a_look_on_a_scene_that_changed_since_are_not_weak_points(scenes, lesson):
    done, _, _ = scenes([[]])
    plan = {"scenes": [{"id": "s1", "checkpoint": None}]}
    found = [{"scene": "s1", "what": "cells differ", "serious": False}]
    sb.jdump(lesson.state / "last_look.json", {"at": sb.fingerprints(lesson, done), "found": found})
    assert len(sb.weak_points(lesson, plan, done)) == 1
    assert sb.weak_points(lesson, plan, [{**done[0], "props": {"a": 1}}]) == [] and lesson.process["remarks_on_earlier_versions"] == 1
    sb.jdump(lesson.state / "last_look.json", found)  # as saved before versions were kept
    assert sb.weak_points(lesson, plan, done) == [] and "1 small remarks from an earlier look" in changes(lesson, [])
    pic = lesson.root / "assets" / "img" / "k_cat.svg"
    pic.parent.mkdir(parents=True, exist_ok=True)
    pic.write_text("<svg/>")
    quiz = [{"id": "c", "props": {"image": "k_cat"}}]
    before = sb.fingerprints(lesson, quiz)
    pic.write_text("<svg></svg>")
    assert sb.fingerprints(lesson, quiz) != before


def test_a_look_left_out_is_on_record(lesson, monkeypatch):
    monkeypatch.setattr(sb, "stage_pictures", lambda *a: {})
    monkeypatch.setattr(sb, "stage_scenes", lambda *a: ([], []))
    monkeypatch.setattr(sb, "consistency", lambda *a: [])
    sb.make_lesson(lesson, {"scenes": []}, look=False)
    sb.report_defects(lesson, [])
    assert json.loads((lesson.out / "gate_report.json").read_text())["how_checked"]["whole_lesson_look"]["done_on_this_version"] is False
    assert "LEFT OUT on this version (--skip-look)" in changes(lesson, [])
    sb.make_lesson(lesson, {"scenes": []})
    assert "done on this version" in changes(lesson, []) and "LEFT OUT" not in changes(lesson, [])


def finished(ls):
    (ls.out / "lesson_DRAFT_VOICE.mp4").write_text("old")
    (ls.out / "measured.json").write_text("{}")
    sb.jdump(ls.out / "gate_report.json", {"pass": True})
    (ls.out / "CHANGES.md").write_text("# Changes")


def test_finished_files_are_retired_as_soon_as_a_scene_is_made_again(scenes, lesson, monkeypatch):
    scenes([[]])
    finished(lesson)
    twin = sb.Lesson("r", "t2", "t1", "T", lesson.look_path)
    finished(twin)
    sb.jdump(lesson.state / "twins.json", ["t2"])
    scenes([])
    assert (lesson.out / "lesson_DRAFT_VOICE.mp4").exists()  # nothing changed, nothing retired
    monkeypatch.setattr(sb, "checks_version", lambda *a: "newer")
    with pytest.raises(StopIteration):  # the run dies during the check
        scenes([])
    for out in (lesson.out, twin.out):
        rep = json.loads((out / "gate_report.json").read_text())
        assert not list(out.glob("lesson*")) and not (out / "measured.json").exists() and (out / "stale" / "lesson_DRAFT_VOICE.mp4").exists()
        assert rep["pass"] is False and "s1 is being checked again" in rep["superseded"]["why"]
        assert (out / "CHANGES.md").read_text().startswith("**Superseded: s1")


def test_a_refused_recording_retires_nothing(lesson, monkeypatch):
    plan = {"scenes": [{"id": "s1", "narration": NARRATION}]}
    monkeypatch.setattr(sb, "spec_of", lambda *a: {})
    finished(lesson)

    def refused(*a, **k):
        raise RuntimeError("quota")
    monkeypatch.setattr(sb, "node", refused)
    with pytest.raises(RuntimeError, match="quota"):
        sb.stage_tts(lesson, plan)
    assert (lesson.out / "lesson_DRAFT_VOICE.mp4").exists()

    def recorded(*a, **k):
        say(lesson, "s1", NARRATION)
        return type("R", (), {"stdout": "ok"})
    monkeypatch.setattr(sb, "node", recorded)
    sb.stage_tts(lesson, plan)
    assert not (lesson.out / "lesson_DRAFT_VOICE.mp4").exists()


def test_older_video_does_not_stay_beside_a_refusal(lesson):
    lesson.out.mkdir(parents=True, exist_ok=True)
    (lesson.out / "lesson_DRAFT_VOICE.mp4").write_text("old")
    with pytest.raises(SystemExit):
        sb.stage_final(lesson, [], "1-2", [DEFECT], weak=[{"scene": "s1", "stage": "plan", "what": "w"}])
    assert not list(lesson.out.glob("lesson*")) and (lesson.out / "stale" / "lesson_DRAFT_VOICE.mp4").read_text() == "old"
    assert json.loads((lesson.out / "gate_report.json").read_text())["weak_points"][0]["what"] == "w"


# ---- facts
def test_every_edit_names_its_source(lesson, monkeypatch):
    replies = [{"errors": [{"quote": "bb", "problem": "p", "replacement": "b2"}]}, {"errors": [{"quote": "cc", "problem": "p", "replacement": "c2"}]}, {"errors": []}]
    monkeypatch.setattr(sb, "ask", lambda *a, **k: json.dumps(replies.pop(0)))
    got = sb.stage_facts(lesson, {"text": "aa bb cc.", "model": sb.JUDGE, "facts": []}, [{"note": "n1", "source": "reviewer"}, {"note": "n2", "source": "manager"}])
    assert got["text"] == "aa b2 c2." and got["checker"] == sb.WRITER
    assert [e["source"].split(",")[0] for e in got["edits"]] == [f"fact-check by {sb.WRITER}", "note supplied by reviewer"]


def test_a_decided_note_is_put_as_an_order_not_a_question(lesson, monkeypatch):
    sent = []
    monkeypatch.setattr(sb, "ask", lambda root, system, user, **k: sent.append(user) or '{"errors": []}')
    sb.stage_facts(lesson, {"text": "aa.", "model": sb.JUDGE, "facts": []}, [{"note": "n", "source": "x", "decided": True}, {"note": "n", "source": "x"}])
    assert "has been decided" in sent[1] and "Judge that point only" in sent[2]


def test_checker_is_never_the_model_that_wrote_the_script(lesson, monkeypatch):
    used = []
    monkeypatch.setattr(sb, "ask", lambda *a, model=None, **k: used.append(model) or '{"errors": []}')
    sb.stage_facts(lesson, {"text": "aa.", "model": sb.WRITER, "facts": []}, [])
    assert used == [sb.JUDGE]


def test_whole_script_is_read(tmp_path):
    (tmp_path / "x.md").write_text("One.\n\nTwo.\n")
    (tmp_path / "x.json").write_text(json.dumps({"model": "m", "plan": {"facts": ["f"]}, "passages": []}))
    assert sb.read_script(tmp_path / "x.md") == {"text": "One.\n\nTwo.", "model": "m", "facts": ["f"]}


@pytest.mark.parametrize(("said", "voiced"), [
    ("When you, you go outside.", "When you go outside."), ("It has this, this triangular bump.", "It has this triangular bump."),
    ("It is, uh, a moon.", "It is a moon."), ("Um, so it turns.", "So it turns."), ("It is uh round.", "It is round."), ("And if you, if you look up.", "And if you look up."),
    ("The the moon.", "The moon."), ("So that, that is it.", "So that is it."),
    *[(x, x) for x in ("That's 65 years later. Sixty-five years.", "It gets much bigger. Much bigger.", "The same one. The same one.", "People who had had measles.",
                       "One becomes two, two become four.", "It is very, very big.", "The fact that that happens.", "The umbrella hums.", "In it, its spin slows.")]])
def test_stumbles_go_and_deliberate_repeats_stay(said, voiced):
    got, changes = sb.smooth_speech(said)
    assert got == voiced and bool(changes) == (said != voiced)


# ---- plan
TEXT = ("Here is a row of three round cells with a notch in each and nothing has happened to any of them so far. "
        "Now a new shape floats in from the left side and there is only one of the cells it can fit, which is the third one here. "
        "And that third cell starts to divide so that there are two and then four and then eight of them by the end.")


def make_plan(**cp):
    c = {"prompt": "Which cell fits?", "prompt_anchor": "Now a new", "options_anchor": "there is only", "options": [{"id": i, "text": f"{i} cell", "why": "No."} for i in ("first", "second", "third")],
         "correct": "third", "resume_phrase": "which is the third", "picture": "q", **cp}
    s = {"purpose": "p", "idea": "i", "board": 1, "placement": "all", "pictures": []}
    return {"cast": [], "pictures": [{"name": "q", "shows": "x", "use": "question", "shape": "tall"}],
            "scenes": [{**s, "first": 1, "last": 1, "kind": "scene", "checkpoint": None}, {**s, "first": 2, "last": 2, "kind": "checkpoint", "checkpoint": c},
                       {**s, "first": 3, "last": 3, "kind": "scene", "checkpoint": None}]}


def test_check_plan(monkeypatch):
    monkeypatch.setattr(sb, "unwritable", lambda t: [])
    sents = sb.sentences(TEXT)

    def check(p, n=1):
        return " | ".join(sb.check_plan(p, sents, TEXT, n))
    assert check(make_plan()) == ""
    assert "wanted 2" in check(make_plan(), 2)
    assert "must come before resume_phrase" in check(make_plan(options_anchor="third one here"))
    assert "occurs 0 times" in check(make_plan(resume_phrase="not there"))
    assert "one of them correct" in check(make_plan(correct="fourth"))
    assert "the answer is spoken" in check(make_plan(options=[{"id": i, "text": t, "why": ""} for i, t in (("first", "x"), ("second", "y"), ("third", "a new shape"))]))
    assert "use \"question\"" in check(make_plan(picture="other"))
    gap = make_plan()
    gap["scenes"].pop()
    assert "not covered" in check(gap)


def remark(scene, serious=True):
    return {"scene": scene, "problem": "two options are right", "fix": "x", "serious": serious}


def test_plan_is_sent_back_and_its_faulty_question_rewritten(lesson, monkeypatch):
    remarks = [[remark(1), remark(1)], [remark(1), remark(2), remark(1)], [remark(2)], []]
    users = []
    better = make_plan(prompt="Which one now?")["scenes"][1]["checkpoint"]
    monkeypatch.setattr(sb, "ask", lambda root, system, user, **k: users.append(user) or json.dumps(better if system == sb.QUESTION_SYSTEM else make_plan()))
    monkeypatch.setattr(sb, "check_plan", lambda *a: [])
    monkeypatch.setattr(sb, "judge_plan", lambda *a: remarks.pop(0))
    plan = sb.stage_plan(lesson, TEXT)
    assert len(users) == 4 and "two options are right" in users[1]  # three plans, then one question
    assert plan["scenes"][1]["checkpoint"]["prompt"] == "Which one now?"
    assert plan["scenes"][1]["id"].endswith("_02_stop") and " ".join(s["narration"] for s in plan["scenes"]) == TEXT


def test_question_that_stays_faulty_is_a_defect(lesson, monkeypatch):
    monkeypatch.setattr(sb, "tool", lambda *a: {})
    monkeypatch.setattr(sb, "scene_system", lambda *a: "system")
    monkeypatch.setattr(sb, "stage_must", lambda *a: {})
    monkeypatch.setattr(sb, "checkpoint_scene", lambda *a: {"id": "c"})
    plan = {"cast": [], "scenes": [{"id": "c", "narration": "n", "idea": "i", "checkpoint": {"x": 1}}], "remarks": [remark(1), remark(1, False)]}
    assert [d["stage"] for d in sb.stage_scenes(lesson, plan, {})[1]] == ["question"]


# ---- pictures
def test_picture_that_never_matches_is_reported(lesson, monkeypatch):
    stroke = {"d": "M 50 50 L 600 600", "color": "ink", "width": 8}

    def ask(root, system, user, images=(), **k):
        return json.dumps({"seen": "a blob", "matches": False, "defects": ["three legs"]} if images else {"strokes": [stroke] * 4})
    monkeypatch.setattr(sb, "ask", ask)
    monkeypatch.setattr(sb, "tool", lambda *a: None)
    p = {"name": "dog", "shows": "a dog", "use": "board", "shape": "square"}
    assert sb.stage_picture(lesson, p)["unresolved"] == ["three legs"]
    monkeypatch.setattr(sb, "ask", lambda *a, images=(), **k: '{"seen": "a dog", "matches": true, "defects": []}' if images else json.dumps({"strokes": [stroke] * 4}))
    assert sb.stage_picture(lesson, p)["unresolved"] == []


def test_line_length():
    assert sb.line_length("M 0 0 L 30 40 L 30 50") == 60
    assert sb.line_length("M 0 0 L 10 0 L 10 10 Z") == pytest.approx(20 + 200 ** 0.5)
    assert sb.line_length("M 0 0 C 10 0 20 0 30 0") == pytest.approx(30)


# ---- scenes
RAW = {"visual_idea": "v", "props": {"marks": [{"id": "t", "kind": "text", "text": "a", "x": 1, "y": 2}]}, "events": [event("one becomes two")]}


def test_try_scene_stops_at_the_cheapest_fault(lesson, monkeypatch):
    monkeypatch.setattr(sb, "tool", lambda *a: pytest.fail("ran the renderer"))
    monkeypatch.setattr(sb, "unwritable", lambda t: [])
    sch = {"props": {"draw_board": SCHEMA}, "actions": {"draw_board": ["draw"]}}
    s = {"id": "s1", "purpose": "p", "idea": "i", "narration": NARRATION, "continues": None, "want": (1, 1, 2)}
    assert sb.try_scene(lesson, sch, {}, [], s, "no json")[1][0][0] == 10
    for bad in ({**RAW, "events": [event("not said")]}, {**RAW, "props": {**RAW["props"], "glow": 1}}, {**RAW, "props": {**RAW["props"], "continues": "s0"}}):
        _, issues, me = sb.try_scene(lesson, sch, {}, [], s, json.dumps(bad))
        assert issues and all(w == 10 for w, _ in issues) and me is None


def test_try_scene_adds_up_code_gate_and_viewer(lesson, monkeypatch):
    say(lesson, "s1", NARRATION)
    monkeypatch.setattr(sb, "unwritable", lambda t: [])
    monkeypatch.setattr(sb, "tool", lambda *a: {"issues": [], "scenes": [timeline([mark("t", 0)])]})
    monkeypatch.setattr(sb, "scene_checks", lambda *a: ["rate"])
    monkeypatch.setattr(sb, "judge_scene", lambda *a: [(sb.SERIOUS, "wrong")])

    def node(ls, script, *a, **k):
        d = lesson.root / a[3]
        d.mkdir(exist_ok=True)
        (d / "gate_report.json").write_text(json.dumps({"exports": [{"failures": [{"scene": "s1", "check": "overlap", "frame": 30, "detail": "x"}, {"scene": "s0", "check": "overlap", "frame": 1, "detail": "y"}]}]}))
    monkeypatch.setattr(sb, "node", node)
    sch = {"props": {"draw_board": SCHEMA}, "actions": {"draw_board": ["draw"]}}
    s = {"id": "s1", "purpose": "p", "idea": "i", "narration": NARRATION, "continues": None, "want": (1, 1, 2)}
    assert [w for w, _ in sb.try_scene(lesson, sch, {}, [], s, json.dumps(RAW))[1]] == [3, 6, 4]


@pytest.fixture
def scenes(lesson, monkeypatch):
    """stage_scenes on a one-scene plan with a scripted judge. Returns run(list of issue lists) -> (defects, prompts sent)."""
    say(lesson, "s1", NARRATION)
    plan = {"cast": [], "pictures": [], "scenes": [{"id": "s1", "purpose": "p", "idea": "i", "placement": "x", "pictures": [], "board": 1, "narration": NARRATION, "checkpoint": None}]}
    monkeypatch.setattr(sb, "tool", lambda *a: {})
    monkeypatch.setattr(sb, "scene_system", lambda *a: "system")
    monkeypatch.setattr(sb, "stage_must", lambda *a: {})

    def run(verdicts, remarks=None):
        prompts = []
        verdicts = iter(verdicts)
        monkeypatch.setattr(sb, "ask", lambda root, system, user, **k: prompts.append(user) or f"raw{len(prompts)}")
        monkeypatch.setattr(sb, "try_scene", lambda ls, sch, sk, done, s, raw: ({"id": s["id"], "props": {}, "raw": raw}, next(verdicts), {"marks": []}))
        done, defects = sb.stage_scenes(lesson, plan, {}, remarks)
        return done, defects, prompts
    return run


def test_scene_with_a_serious_defect_is_never_accepted_quietly(scenes):
    bad = [(sb.SERIOUS, "the ring is on the wrong cell")]
    done, defects, prompts = scenes([bad, [(6, "gate")], bad])
    assert len(prompts) == 3 and done[0]["raw"] == "raw1"
    assert defects == [{"scene": "s1", "stage": "scenes", "what": "the ring is on the wrong cell"}]


def test_small_remarks_get_one_more_round_then_stay(scenes):
    _, defects, prompts = scenes([[(3, "rate")], [(3, "rate")]])
    assert len(prompts) == 2 and defects == [] and "rate" in prompts[1]


def test_saved_scene_is_reused_and_remarks_reopen_it(scenes):
    scenes([[]])
    assert scenes([])[2] == []  # same inputs: neither the model nor the judge is asked
    _, _, prompts = scenes([[]], {"s1": ["colour differs from scene 4"]})
    assert len(prompts) == 1 and "colour differs from scene 4" in prompts[0] and "raw1" in prompts[0]


def test_new_voice_timing_checks_the_old_scene_before_rewriting_it(scenes, lesson):
    scenes([[]])
    say(lesson, "s1", NARRATION, 0.12)
    done, _, prompts = scenes([[]])
    assert prompts == [] and done[0]["raw"] == "raw1"


def test_serious_look_at_the_whole_sends_the_scene_back(lesson, monkeypatch):
    seen = []
    looks = [[{"scene": "s1", "what": "blue before", "fix": "red", "serious": True}], []]
    monkeypatch.setattr(sb, "stage_pictures", lambda *a: {})
    monkeypatch.setattr(sb, "stage_scenes", lambda ls, plan, pics, remarks: seen.append(json.dumps(remarks)) or ([], []))
    monkeypatch.setattr(sb, "consistency", lambda *a: looks.pop(0))
    assert sb.make_lesson(lesson, {"scenes": []})[2] == []
    assert "blue before" not in seen[0] and "blue before" in seen[1]


def test_whole_lesson_faults_that_stay_are_defects(lesson, monkeypatch):
    monkeypatch.setattr(sb, "stage_pictures", lambda *a: {"dog": {"name": "dog", "unresolved": ["three legs"]}})
    monkeypatch.setattr(sb, "stage_scenes", lambda *a: ([], []))
    monkeypatch.setattr(sb, "consistency", lambda *a: [{"scene": "s1", "what": "w", "fix": "f", "serious": True}])
    assert [d["stage"] for d in sb.make_lesson(lesson, {"scenes": []})[2]] == ["pictures", "consistency"]


# ---- questions, final
def test_checkpoint_scene_pulls_a_late_question_forward(tmp_path, monkeypatch):
    ls = make_lesson_dir(tmp_path, monkeypatch, "morphed")
    say(ls, "c1", TEXT)
    s = {**make_plan(prompt_anchor="there is only", options_anchor="it can fit")["scenes"][1], "id": "c1", "narration": TEXT}
    sc = sb.checkpoint_scene(ls, s, "left")
    ev = {e["target"]: TEXT.index(e["anchor_phrase"]) * 0.1 for e in sc["events"]}
    assert ev["image"] == 0 and ev["prompt"] <= sb.MAX_STILL_S + 1 < TEXT.index("there is only") * 0.1
    assert "why" not in next(o for o in sc["checkpoint"]["options"] if o["id"] == "third")
    assert sb.check_anchors(sc["events"], TEXT, ["show"]) == []


DEFECT = {"scene": "s1", "stage": "scenes", "what": "wrong cell"}


def test_final_refuses_unresolved_defects(lesson, monkeypatch):
    monkeypatch.setattr(sb, "node", lambda *a, **k: pytest.fail("went on"))
    with pytest.raises(SystemExit) as e:
        sb.stage_final(lesson, [], "1-2", [DEFECT])
    assert e.value.code not in (0, None)
    rep = json.loads((lesson.out / "gate_report.json").read_text())
    assert rep["pass"] is False and rep["unresolved_defects"] == [DEFECT]


def test_allowed_defects_are_still_on_record_and_a_failed_gate_still_stops(lesson, monkeypatch):
    def node(passed):
        def run(ls, script, *a, **k):
            if "gate" in script:
                (ls.out / "gate_report.json").write_text(json.dumps({"pass": passed, "exports": [{"seconds": 9, "failures": [{"scene": "s1"}]}]}))
            return type("R", (), {"stdout": "x"})
        return run
    monkeypatch.setattr(sb, "tool", lambda *a: {})
    monkeypatch.setattr(sb, "rates", lambda tl: {"new_elements_per_min": 9, "morphs_per_min": 4, "pen_switches_per_min": 4, "wpm": 4, "element_build_s": 4, "motion_fraction": 1})
    monkeypatch.setattr(sb, "normalise", lambda ls: {})
    monkeypatch.setattr(sb, "is_draft", lambda *a: False)
    monkeypatch.setattr(sb, "node", node(True))
    stats = sb.stage_final(lesson, [], "1-20", [DEFECT], allow=True)
    rep = json.loads((lesson.out / "gate_report.json").read_text())
    assert rep["pass"] is False and rep["unresolved_defects"] == [DEFECT]
    assert "new elements per min" in rep["weak_points"][0]["what"]
    assert not stats["planned_rates"]["new_elements_per_min"]["in_range"] and stats["planned_rates"]["wpm"]["in_range"]
    assert rep["weak_points"][0]["stage"].startswith("planned")
    (lesson.out / "CHANGES.md").write_text("")
    monkeypatch.setattr(sb, "measure", lambda ls: {"new_elements_per_min": {"rendered": 8.1, "teacher_range": [2, 8], "in_range": False}})
    sb.stage_final(lesson, [], "1-20")
    t = (lesson.out / "CHANGES.md").read_text()
    assert "measured on the MP4 (measured.json): 1." in t and "8.1" in t and "9" not in t  # one set of numbers
    monkeypatch.setattr(sb, "node", node(False))
    with pytest.raises(SystemExit, match="gate fails"):
        sb.stage_final(lesson, [], "1-20")


def test_hand_edits_are_counted_from_the_stored_replies(lesson):
    s = {"id": "s1", "purpose": "p", "idea": "i", "narration": NARRATION, "checkpoint": None}
    raw = json.dumps(RAW)
    sb.jdump(lesson.root / "cache" / "a.json", {"text": raw})
    sb.jdump(lesson.state / "scenes" / "s1.json", {"raw": raw})
    sc = sb.build_scene(lesson, s, RAW, RAW["props"]["marks"], RAW["events"])
    assert sb.hand_edits(lesson, {"scenes": [s]}, {}, [sc]) == []
    assert sb.hand_edits(lesson, {"scenes": [s]}, {}, [{**sc, "events": []}]) == ["s1"]


def test_changes_file_credits_sources_and_lists_defects(lesson):
    facts = {"edits": [{"quote": "a", "replacement": "b", "problem": "p", "source": "note supplied by reviewer"}], "smoothed": [{"before": "you, you go", "after": "you go"}], "characters": []}
    sb.write_changes(lesson, facts, {"path": "x.md", "model": "m"}, [], ["s2"], [DEFECT])
    t = (lesson.out / "CHANGES.md").read_text()
    assert "Source: note supplied by reviewer" in t and "1 in s2" in t and "you, you go" in t and "wrong cell" in t


def test_no_lesson_is_hard_coded():
    """Topic, script and examples of one lesson must not leak into the code or the prompts."""
    src = Path(sb.__file__).read_text().lower()
    assert [w for w in ("vaccine", "island", "syringe", "lymph", "receptor", "measles", "doctor", "needle") if w in src] == []


def test_writer_and_judge_must_differ(monkeypatch):
    monkeypatch.setattr(sb, "JUDGE", sb.WRITER)
    monkeypatch.setattr("sys.argv", ["x", "--run", "r", "--name", "n", "--script", "s", "--teacher", "t", "--look", "l", "--title", "T"])
    with pytest.raises(SystemExit) as e:
        sb.main()
    assert e.value.code == 2


def test_a_thing_that_comes_back_is_one_drawing(lesson, monkeypatch):
    (lesson.root / "assets" / "img").mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(lesson, "look", {**lesson.look, "canvas": {**lesson.look["canvas"], "palette": [{"role": "ink", "hex": "#ffffff"}, {"role": "warm", "hex": "#ff0000"}]}})

    def pic(n, *ds):
        return {"name": n, "key": f"k_{n}", "box": [1000, 1000], "use": "question", "strokes": [{"d": d, "color": "ink", "width": 5} for d in ds]}
    pics = {"a": pic("a", "M 100 100 L 200 300", "M 0 900 L 900 900"), "b": pic("b", "M 500 40 L 540 90", "M 0 800 L 900 800")}
    x = {"name": "bug", "shows": "a bug", "from": "a", "strokes": [0], "color": "warm", "in": [{"picture": "b", "strokes": [0], "scale": 0.5}]}
    out = sb.share(lesson, pics, [x])
    assert out["bug"]["strokes"][0]["d"] == "M 10.0 10.0 L 110.0 210.0" and out["bug"]["box"] == [120, 220] and out["bug"]["use"] == "board"
    assert out["b"]["strokes"][0]["d"] == "M 495.0 -10.0 L 545.0 90.0" and len(out["b"]["strokes"]) == 2
    assert [s["color"] for s in out["a"]["strokes"]] == ["warm", "ink"]
