"""Cross-provider LLM judge (Gemini). DIAGNOSTIC ONLY: never a gate, never a threshold.

Two questions, each asked in both orders (A/B swapped), each with a "cannot_tell" option, names masked,
fixed seeds, replies cached on disk:
  rvg   "which passage is the real human transcript?"   generated vs real target teacher
  attr  "which candidate is by the teacher of these excerpts?"   generated vs real other educator,
        and generated vs real target teacher
Controls run through the same prompts: real-vs-real (should be a coin flip or cannot_tell) and
real target vs real other educator (should be ~100%).
The topic is NOT masked here (a judge has to read natural text), so outside topic-matched mode the subject
can give the answer away. That is one reason this is a diagnostic.
"""
import random
from concurrent.futures import ThreadPoolExecutor

from llm import gemini
from stats import cluster_bootstrap, rnd
from text import raw_window

PASSAGE = 250
RVG_SYS = ("You compare two passages of spoken teaching. Names are replaced with [name]. One passage may be a "
           "verbatim transcript of a real human teacher and the other an AI-written imitation, or both may come "
           "from the same kind of source. Judge by voice and delivery (rhythm, hedges, self-corrections, how ideas "
           "are introduced), not by subject matter.")
RVG_Q = ('Which passage is the real human transcript? Return JSON {"answer": "A" | "B" | "cannot_tell", '
         '"confidence": 0-100, "reason": "one sentence"}. Use "cannot_tell" if you cannot tell or think both are '
         "the same kind of source.")
ATTR_SYS = ("You are an expert in authorship attribution of spoken teaching. You get excerpts from one teacher's "
            "video transcripts, then two candidate passages. Names are replaced with [name]. Judge by voice: "
            "sentence rhythm, person and address, hedges, verbal habits, how ideas are introduced. Ignore subject "
            "matter: a candidate may be on a topic the teacher never covered.")
ATTR_Q = ('Which candidate is by the same teacher as the excerpts? Return JSON {"answer": "A" | "B" | '
          '"cannot_tell", "confidence": 0-100, "reason": "one sentence"}. Use "cannot_tell" if you cannot tell, '
          "or think neither or both are.")


def _ask(system, head, first, second, question, seed):
    user = f"{head}=== Passage A ===\n{first}\n\n=== Passage B ===\n{second}\n\n{question}"
    r = gemini(system, user, seed=seed)
    a = str(r.get("answer", "")).strip().lower()
    return ("A" if a == "a" else "B" if a == "b" else "cannot_tell"), r.get("reason", "")


def pair(task, x_text, y_text, excerpts, seed):
    """Ask once with X first and once with Y first. Returns the share of the two orders in which X was picked
    (0, 0.5 or 1), the share answered cannot_tell, and whether the same passage won both orders."""
    system, q = (RVG_SYS, RVG_Q) if task == "rvg" else (ATTR_SYS, ATTR_Q)
    head = ""
    if excerpts:
        head = "=== Excerpts from the teacher ===\n" + "\n\n".join(
            f"[excerpt {i + 1}] {e}" for i, e in enumerate(excerpts)) + "\n\n"
    a1, why1 = _ask(system, head, x_text, y_text, q, seed)
    a2, why2 = _ask(system, head, y_text, x_text, q, seed)
    picks = [a1 == "A", a2 == "B"]
    cant = [a1 == "cannot_tell", a2 == "cannot_tell"]
    return {"x_picked": sum(picks) / 2, "cannot_tell": sum(cant) / 2,
            "consistent": (a1, a2) in (("A", "B"), ("B", "A")), "first_slot_picked": ((a1 == "A") + (a2 == "A")) / 2,
            "reasons": [why1, why2]}


def run_item(name, text, teacher_docs, other_docs, ref_docs, mask_names, n_pairs, seed, is_real_video=None):
    """All judge pairs for one text X (a generated script, a control, or a real held-out window source).

    teacher_docs: real target-teacher videos to draw the real passage from; other_docs: other educators' videos;
    ref_docs: videos the attribution excerpts come from. A real passage never comes from the same video as the
    excerpts or as X.
    """
    jobs = []
    for i in range(n_pairs):
        rng = random.Random(f"{seed}-{name}-{i}")
        x = mask_names(raw_window(text, PASSAGE, rng))
        n = len(x.split())
        real_pool = [d for d in teacher_docs if d["video_id"] != is_real_video]
        real_doc = rng.choice(real_pool)
        real = mask_names(raw_window(real_doc["text"], n, rng))
        other_doc = rng.choice(other_docs)
        other = mask_names(raw_window(other_doc["text"], n, rng))
        refs = [d for d in ref_docs if d["video_id"] not in (real_doc["video_id"], is_real_video)] or ref_docs
        excerpts = [mask_names(raw_window(rng.choice(refs)["text"], 180, rng)) for _ in range(3)]
        base = {"item": name, "i": i, "cluster": name}
        jobs.append(({**base, "task": "rvg"}, ("rvg", x, real, None, seed)))
        jobs.append(({**base, "task": "attr_vs_other", "other": other_doc["teacher"]}, ("attr", x, other, excerpts, seed)))
        if is_real_video is None:  # generated vs the real teacher, with the teacher's excerpts shown
            jobs.append(({**base, "task": "attr_vs_real"}, ("attr", x, real, excerpts, seed)))
    def safe(job):  # one failed pair must not lose the others; replies are cached, so a rerun resumes
        try:
            return pair(*job[1])
        except Exception as e:
            return {"error": str(e)[:300]}
    with ThreadPoolExecutor(4) as ex:
        return [{**meta, **res} for (meta, _), res in zip(jobs, ex.map(safe, jobs), strict=True)]


def summarise(rows):
    """Per item and task: mean share X was picked. Pairs from one script are NOT independent, so a single item
    gets no interval; `group` pools items and resamples whole items (needs >= 3)."""
    out = {}
    for item in dict.fromkeys(r["item"] for r in rows):
        out[item] = {}
        for task in dict.fromkeys(r["task"] for r in rows if r["item"] == item):
            rs = [r for r in rows if r["item"] == item and r["task"] == task]
            out[item][task] = {"x_picked": rnd(sum(r["x_picked"] for r in rs) / len(rs)),
                               "cannot_tell": rnd(sum(r["cannot_tell"] for r in rs) / len(rs)),
                               "order_consistent": rnd(sum(r["consistent"] for r in rs) / len(rs)),
                               "first_slot_picked": rnd(sum(r["first_slot_picked"] for r in rs) / len(rs)),
                               "n_pairs": len(rs), "n_calls": 2 * len(rs)}
    return out


def group(rows, items, task):
    rs = [r for r in rows if r["item"] in items and r["task"] == task]
    if not rs:
        return None
    mean = lambda x: sum(r["x_picked"] for r in x) / len(x)  # noqa: E731
    return {"x_picked": rnd(mean(rs)), "ci95_by_script": cluster_bootstrap(rs, mean, n=1000),
            "n_scripts": len({r["item"] for r in rs}), "n_pairs": len(rs)}
