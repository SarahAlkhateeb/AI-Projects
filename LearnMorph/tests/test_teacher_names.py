"""Teacher names live in teachers/<teacher_id>.json, not in code, and are masked everywhere text is cleaned."""
import json

import pytest

import style_traits as st


def all_names():
    return [n for f in sorted(st.TEACHERS_DIR.glob("*.json")) for n in json.loads(f.read_text())["display_names_to_mask"]]


def test_every_listed_name_is_masked():
    names = all_names()
    assert names
    for n in names:
        assert st.norm(f"as {n} says, and {n.lower()}'s video") == "as [name] says, and [name]'s video"
        assert st.norm(n.replace(" ", "")) == "[name]"


def test_names_only_match_whole_words(tmp_path):
    (tmp_path / "t.json").write_text(json.dumps({"display_names_to_mask": ["Sam", "Open School"]}))
    rx = st.load_mask_names(tmp_path)
    assert rx.sub("[name]", "Sam and the same sample at openschool, Open  School") == \
        "[name] and the same sample at [name], [name]"


def test_missing_teacher_files_fail_loudly(tmp_path):
    with pytest.raises(FileNotFoundError):
        st.load_mask_names(tmp_path)
