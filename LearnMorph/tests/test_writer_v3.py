"""writer_v3 without API calls and without the real corpus."""
import json
import random

import pytest

import writer_v3 as w


def fake_docs(prefix, n=4):
    return [{"teacher": "t1", "video_id": f"{prefix}{i}", "title": f"Lesson {i}", "split": prefix,
             "words": 3000, "text": " ".join(f"{prefix} sentence number {k} of video {i} goes here."
                                             for k in range(400))} for i in range(n)]


@pytest.fixture
def corpus(monkeypatch):
    asked = []

    def fake_load(split, teacher=None):
        asked.append(split)
        assert split in ("train", ("train", "distractor")), f"writer asked for {split}"
        return fake_docs("train")
    monkeypatch.setattr(w, "load", fake_load)
    return asked


def plan():
    beat = {"beat": "hook", "goal": "G", "example_or_picture": "E"}
    return {"facts": ["F1"], "passages": [{"beats": [{**beat, "goal": f"goal{i}"}]} for i in range(w.N_PASSAGES)]}


@pytest.mark.parametrize("arm", ["F", "B"])
def test_prompt_uses_train_text_only(corpus, arm):
    ctx = w.context("t1", "Any topic", arm)
    system = w.build_system(ctx, [("real words", "generic words")])
    assert all(v.startswith("train") for v, _ in ctx)
    assert "train sentence" in system and "real words" in system and "generic words" in system
    assert set(corpus) == {"train"}


def test_context_size_per_arm(corpus):
    assert len(w.context("t1", "Any topic", "F")) == 3
    (_, text), = w.context("t1", "Any topic", "B")
    assert 1500 <= len(text.split()) <= w.CONTEXT_WORDS


def test_topic_near_a_train_video_is_kept_out(monkeypatch):
    docs = [*fake_docs("train", 2), {**fake_docs("x", 1)[0], "title": "Viruses"}]
    monkeypatch.setattr(w, "load", lambda *a: docs)
    assert "x0" not in {d["video_id"] for d in w.train_docs("t1", "How vaccines work")}
    assert "x0" in {d["video_id"] for d in w.train_docs("t1", "Leap years")}


def test_teacher_names_and_channel_plugs_never_reach_the_prompt():
    out = w.tidy("Hi, this is Khan Academy. Keep this one. Support me on Patreon.")
    assert out == "Keep this one."


def test_passages_split_in_order_and_see_earlier_text():
    first, last = w.build_user("T", plan(), 0, ""), w.build_user("T", plan(), w.N_PASSAGES - 1, "EARLIER")
    assert "very start" in first and "so_far" not in first
    assert "EARLIER" in last and "ends with this passage" in last
    assert f"passage {w.N_PASSAGES} <- write this one now" in last and "passage 1 <- " not in last


def test_run_of_stops_at_a_sentence_end():
    assert w.run_of("One two three. Four five six. Seven eight.", 6) == "One two three. Four five six."


def test_check_rejects_copying_names_and_length():
    source = " ".join(f"word{i}" for i in range(50))
    filler = " ".join(f"new{i}" for i in range(w.PASSAGE_WORDS))
    assert w.check(filler, [source]) == []
    assert "copies 12 words" in w.check(filler + " " + " ".join(source.split()[:12]), [source])
    assert w.check(filler + " Khan Academy", [source]) == ["names the teacher or channel"]
    assert w.check("too short", [source]) == ["2 words"]


def talk(style, n, rng):
    noun = ["stone", "river", "engine", "planet", "market", "garden"]
    a = "so what we are going to do is take this {} and then we can see that it is just the same as the {} right"
    b = "however the {} was found by many of those who had never been there although some of them wrote about a {}"
    return " ".join((a if style == "a" else b).format(rng.choice(noun), rng.choice(noun)) for _ in range(n))


def test_reranker_prefers_same_author():
    rng = random.Random(0)
    docs = [{"teacher": t, "video_id": f"{t}{i}", "text": talk(s, 80, rng)}
            for t, s in (("me", "a"), ("other1", "b"), ("other2", "b")) for i in range(2)]
    order, scores = w.Reranker("me", docs).rank([talk("b", 20, rng), talk("a", 20, rng)])
    assert order[0] == 1
    assert scores[1] > scores[0]


def test_caption_marks_changes_punctuation_only():
    raw = 'He said "stop" (twice): wait; go \u2014 now! Is it 3:15?'
    out = w.caption_marks(raw, {})
    assert out == "He said stop, twice, wait, go, now. Is it 3:15?"
    assert w.words_of(out) == w.words_of(raw)


def test_arm_e_prefers_the_teachers_sentence_length(monkeypatch):
    short, long = " ".join(["one two three."] * 130), " ".join(["a b c d e f g h i j k l m n o p q r s t."] * 20)
    monkeypatch.setattr(w, "ask", lambda s, u, m, i: [short, long][i])

    class ByLength:
        def rank(self, texts):
            return [0, 1], [2, 1]
    real = {"mean": 20, "marks": {}}
    assert w.write_passage("s", "u", "m", [], 2, ByLength())[0] == short
    assert w.write_passage("s", "u", "m", [], 2, ByLength(), real)[0] == long


def test_resume_from_cache_makes_no_second_call(monkeypatch, tmp_path):
    calls = []

    def fake_post(payload):
        calls.append(payload)
        return {"content": [{"type": "text", "text": "hello"}], "stop_reason": "end_turn", "usage": {}}
    monkeypatch.setattr(w, "RUN", tmp_path)
    monkeypatch.setattr(w, "_post", fake_post)
    monkeypatch.setattr(w.runmeta, "record", lambda *a: None)
    assert w.ask("s", "u") == w.ask("s", "u") == "hello"
    assert len(calls) == 1
    w.ask("s", "u", sample=1)
    assert len(calls) == 2


def test_spend_counts_every_token_kind(monkeypatch, tmp_path):
    monkeypatch.setattr(w, "RUN", tmp_path)
    row = {"model_requested": w.SONNET, **dict.fromkeys(w.runmeta.TOKEN_KEYS, 1_000_000)}
    (tmp_path / "usage.jsonl").write_text(json.dumps(row) + "\n")
    assert w.spent() == pytest.approx(sum(w.PRICES[w.SONNET]))


# ---- review fixes: failures are recorded and surfaced, marks come from train counts, frozen text stays out
TWO = [{"beats": []}, {"beats": []}]


@pytest.fixture
def lesson(corpus, monkeypatch):
    """write_lesson with every model stage stubbed; the writer's reply is set through `reply`."""
    reply = {"text": " ".join(["word"] * w.PASSAGE_WORDS)}
    monkeypatch.setattr(w, "make_plan", lambda *a, **k: {"facts": [], "passages": TWO})
    monkeypatch.setattr(w, "contrast_pairs", lambda *a: [("r", "g")])
    monkeypatch.setattr(w, "move_grammar", lambda t: {"beats": {}})
    monkeypatch.setattr(w, "ask", lambda *a, **k: reply["text"])
    monkeypatch.setattr(w.runmeta, "start", lambda *a: None)
    return reply


def run_main(monkeypatch, tmp_path, *extra, arm="B"):
    monkeypatch.setattr(w, "RUN", tmp_path)
    monkeypatch.setattr("sys.argv", ["writer_v3.py", "--teacher", "t1", "--topic", "Leap years", "--arm", arm,
                                     "--out", str(tmp_path), *extra])
    w.main()


def test_failed_passage_is_recorded_and_fails_the_run(lesson, monkeypatch, tmp_path, capsys):
    lesson["text"] = "too short"
    with pytest.raises(SystemExit) as e:
        run_main(monkeypatch, tmp_path)
    assert e.value.code not in (0, None)
    meta = json.loads((tmp_path / "B_t1_leap_years.json").read_text())
    assert meta["issues"] == [{"passage": 1, "problem": "2 words"}, {"passage": 2, "problem": "2 words"}]
    assert "FAILED CHECKS" in capsys.readouterr().out
    run_main(monkeypatch, tmp_path, "--allow-failed")  # explicit consent: exits normally


def test_clean_run_has_no_issues_and_exits_normally(lesson, monkeypatch, tmp_path):
    run_main(monkeypatch, tmp_path)
    assert json.loads((tmp_path / "B_t1_leap_years.json").read_text())["issues"] == []


def test_restore_pass_that_never_passes_is_recorded(lesson, monkeypatch, tmp_path):
    good = lesson["text"]
    monkeypatch.setattr(w, "ask", lambda s, *a, **k: "too short" if "restore" in s else good)
    monkeypatch.setattr(w, "Reranker", lambda t: type("R", (), {"rank": lambda self, x: (list(range(len(x))), x)})())
    with pytest.raises(SystemExit):
        run_main(monkeypatch, tmp_path, arm="D")
    meta = json.loads((tmp_path / "D_t1_leap_years.json").read_text())
    assert [i["passage"] for i in meta["issues"]] == [1, 2]
    assert "restore" in meta["issues"][0]["problem"]
    assert meta["passages"][0]["text"] == good


def test_punctuation_set_comes_from_the_teachers_own_counts():
    plain, dashed = "One two three, four. " * 100, "One two -- three four. " * 100
    assert w.used_marks([plain, plain]) == {}
    assert w.used_marks([dashed, dashed]) == {"--": pytest.approx(200, rel=0.01)}
    assert w.used_marks([dashed, *[plain] * 9]) == {}  # one video's habit is not the teacher's
    assert w.caption_marks("Go \u2014 now (ok)", {"--": 5.4}) == "Go -- now, ok"
    assert w.caption_marks("Go -- now", {"--": 5.4}) == "Go -- now"
    assert w.caption_marks("Go -- now", {}) == "Go, now"
    real = {"mean": 20, "spread": [5, 15, 40], "questions": 1, "fillers": 1, "doubled words": 1, "and_so": 0.1}
    assert "--" in w.target_block({**real, "marks": {"--": 5.4}})
    assert "--" not in w.target_block({**real, "marks": {}})


def test_reranker_loads_train_and_distractor_only(monkeypatch):
    asked = []

    def fake_load(split, teacher=None):
        asked.append(split)
        return [{**d, "teacher": t} for t in ("t1", "t2", "t3") for d in fake_docs("train", 1)]
    monkeypatch.setattr(w, "load", fake_load)
    w.Reranker("t1")
    assert {s for a in asked for s in ([a] if isinstance(a, str) else a)} == {"train", "distractor"}


def test_main_drops_permission_to_read_frozen_text(lesson, monkeypatch, tmp_path):
    seen = []
    monkeypatch.setenv("LM_ALLOW_FROZEN", "1")
    monkeypatch.setattr(w, "move_grammar", lambda t: seen.append(w.os.environ.get("LM_ALLOW_FROZEN")) or {"beats": {}})
    run_main(monkeypatch, tmp_path)
    assert set(seen) == {None}
    assert "LM_ALLOW_FROZEN" not in w.os.environ


def test_openings_from_same_area_videos_are_logged(monkeypatch):
    docs = fake_docs("train", 2)
    docs[0]["topic"], docs[1]["topic"] = "biology", "history"
    monkeypatch.setattr(w, "load", lambda *a: docs)
    quote = {i: docs[i]["text"][:60] for i in (0, 1)}
    got = w.near_openings("t1", "How vaccines train the immune system", [quote[0], quote[1]])
    assert [(g["video_id"], g["topic"]) for g in got] == [("train0", "biology")]
    assert w.near_openings("t1", "How a bill becomes law", [quote[0], quote[1]]) == []
    assert w.near_openings("t1", "A subject nobody mapped", [quote[0]]) is None  # unknown is said, not passed as clean


# ---- round 3: numbers, sentence length and questions follow the teacher's counts
def test_number_style_is_counted_from_text():
    text = "We have two dogs and 3 cats, about 25 birds in 1789, or 40% of them. " * 10
    got = w.number_style([text])
    assert got["digits"] == pytest.approx(1000 * 4 / 16)
    assert got["small_in_words"] == 0.5  # "two" against "3"
    assert got["large_in_digits"] == 1.0
    assert got["percent"] == "%"
    assert w.number_style(["ninety percent of twelve people " * 10])["large_in_digits"] == 0
    assert w.number_style(["ninety percent of twelve people " * 10])["percent"] == "percent"


REAL = {"mean": 20, "spread": [5, 15, 40], "questions": 5, "fillers": 12, "doubled words": 10, "and_so": 0.3, "marks": {},
        "numbers": {"digits": 15, "small_in_words": 0.7, "large_in_digits": 0.95, "percent": "%"}}


def test_c2_targets_leave_out_fillers_and_doubled_words():
    c2, e2, e = w.target_block(REAL, "C2"), w.target_block(REAL, "E2"), w.target_block(REAL)
    for block in (c2, e2):
        assert "average 20 words" in block and "2 question(s)" in block and "6 number(s) in digits" in block
    assert "filler" not in c2 and "said twice" not in c2 and "Punctuation" not in c2
    assert "filler" in e2 and "in digits" not in e


def test_off_target_measures_distance_outside_the_bands():
    def lesson(n_q, n_digits):
        ss = ["word " * 19 + "end"] * 50
        ss = [x + ("?" if i < n_q else ".") for i, x in enumerate(ss)]
        return " ".join(ss).replace("word", "7", n_digits)
    assert w.off_target(lesson(5, 15), REAL) == 0
    assert w.off_target(lesson(6, 17), REAL) == 0  # inside 30%
    assert w.off_target(lesson(10, 15), REAL) == pytest.approx(0.7)
    assert w.off_target(lesson(5, 30), REAL) > w.off_target(lesson(5, 22), REAL) > 0


def test_candidates_are_ordered_by_the_whole_lesson_so_far(monkeypatch):
    plain = " ".join(["one two three four five six seven eight nine ten and then some more words come along here okay."] * 20)
    asks = plain.replace("okay.", "okay?", 2)
    monkeypatch.setattr(w, "ask", lambda s, u, m, i: [plain, asks][i])
    ranker = type("R", (), {"rank": lambda self, x: ([0, 1], [2, 1])})()
    real = {**REAL, "numbers": {**REAL["numbers"], "digits": 0}}
    pick = lambda so_far: w.write_passage("s", "u", "m", [], 2, ranker, real, "C2", so_far)[0]  # noqa: E731
    assert pick("") == asks  # no questions yet: the one that asks goes first although the reranker prefers the other
    assert pick(plain.replace("okay.", "okay?", 4)) == plain  # enough already


def test_no_plan_ablation_hides_content_but_keeps_the_beats():
    full, bare = w.build_user("T", plan(), 0, ""), w.build_user("T", plan(), 0, "", content=False)
    assert "goal0" in full and "F1" in full
    assert "goal0" not in bare and "F1" not in bare and "[hook]" in bare


def test_e3_has_stronger_sentence_length_control_and_no_plan(lesson, monkeypatch, tmp_path):
    e2, e3 = w.target_block(REAL, "E2"), w.target_block(REAL, "E3")
    assert "between 17 and 23" in e3 and "between 17 and 23" not in e2
    text = " ".join([" ".join(["w"] * 21 + ["end."])] * 20)  # 22 words a sentence, 10% over the target of 20
    real = {**REAL, "questions": 0, "numbers": {**REAL["numbers"], "digits": 0}}
    assert w.off_target(text, real) == 0
    assert w.off_target(text, real, w.LENGTH_TOLERANCE["E3"]) == pytest.approx(0.05)
    sent = []
    good = lesson["text"]
    monkeypatch.setattr(w, "ask", lambda s, u, *a, **k: sent.append(u) or good)
    monkeypatch.setattr(w, "make_plan", lambda *a, **k: {**plan(), "facts": ["SECRETFACT"]})
    monkeypatch.setattr(w, "Reranker", lambda t: type("R", (), {"rank": lambda self, x: (list(range(len(x))), x)})())
    run_main(monkeypatch, tmp_path, arm="E3")
    assert sent and all("SECRETFACT" not in u and "goal0" not in u and "[hook]" in u for u in sent)


# ---- short lessons
@pytest.fixture
def short(monkeypatch):
    for k, v in w.SHORT_SHAPE.items():
        monkeypatch.setattr(w, k, v)


def test_short_lesson_is_480_to_540_words_and_ends_on_a_statement(short):
    text = lambda n, end=".": " ".join(["word"] * (n - 1)) + " end" + end  # noqa: E731
    assert w.check_short(text(250), 0, "") == []
    assert w.check_short(text(300), 0, "") == ["300 words, wanted 225-285"]
    assert w.check_short(text(250), 1, text(250)) == []
    assert w.check_short(text(200), 1, text(250)) == ["lesson is 450 words, wanted 480-540"]
    assert w.check_short(text(250, "?"), 1, text(250)) == ["lesson ends on a question"]


def test_short_targets_are_spread_over_the_whole_lesson(short):
    real = {**REAL, "questions": 2.5}  # 1.3 questions in 510 words: one, not one per passage
    assert "1 question(s)" in w.target_block(real, "C2", 0) and "0 question(s)" in w.target_block(real, "C2", 1)


def test_brief_and_fact_rules_reach_the_planner_and_the_writer(short, corpus, monkeypatch):
    sent = []
    monkeypatch.setattr(w, "move_grammar", lambda t: {"mean_words_per_beat": 150, "beats": {"hook": {}},
                                                      "lessons_open_with": {}, "lessons_end_with": {}})
    monkeypatch.setattr(w, "ask", lambda s, u, *a, **k: sent.append(u) or {"facts": ["F1"], "passages": TWO})
    brief = {"facts": ["BRIEFFACT"], "rules": ["BRIEFRULE"], "notes": {"t1": "NOTE1", "t2": "NOTE2"}}
    got = w.make_plan("t1", "Topic", brief)
    assert "BRIEFFACT" in sent[0] and "BRIEFRULE" in sent[0] and "NOTE1" in sent[0] and "NOTE2" not in sent[0]
    user = w.build_user("Topic", got, 1, "EARLIER")
    assert "BRIEFRULE" in user and "answer every question" in user


def test_short_mode_asks_again_when_every_candidate_fails(short, monkeypatch):
    good = " ".join(["word"] * 249) + " end."
    monkeypatch.setattr(w, "ask", lambda s, u, m, i: good if i == 5 else "too short.")
    ranker = type("R", (), {"rank": lambda self, x: (list(range(len(x))), [0] * len(x))})()
    text, info = w.write_passage("s", "u", "m", [], 4, ranker, extra_check=lambda t: w.check_short(t, 0, ""))
    assert text == good and len(info["candidates"]) == 8
