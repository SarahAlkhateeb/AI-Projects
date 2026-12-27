"""The storyboard writer is told about templates and props in learnmorph_video.TEMPLATES; Remotion renders
whatever remotion/src/templates/index.tsx exports. The two lists are kept in step by hand, so check them.

Read-only regex parse of index.tsx. If that file is restructured, update the parsing here."""
import re
from pathlib import Path

import pytest

import learnmorph_video

TSX = Path(__file__).resolve().parents[1] / "remotion" / "src" / "templates" / "index.tsx"
INJECTED = {"theme", "continued", "prev"}  # passed by Lesson.tsx / safe(), never written by the LLM


def exported_templates(src):
    """{'title_card': 'TitleCard', ...} from `export const TEMPLATES ... = { ... };`"""
    m = re.search(r"export const TEMPLATES\b[^=]*=\s*\{(.*?)\};", src, re.S)
    assert m, "could not find `export const TEMPLATES = {...}` in index.tsx"
    return dict(re.findall(r"(\w+)\s*:\s*(\w+)", m.group(1)))


def component_props(src, component):
    """(destructured prop names, rest name or None) from `const Component = ({ a, b = [], ...rest }: P) =>`."""
    m = re.search(rf"const {component} = \(\{{([^}}]*)\}}\s*:\s*P\)", src)
    assert m, f"could not find the props of component {component} in index.tsx"
    items = [i.split("=")[0].strip() for i in re.sub(r"\[[^\]]*\]", "", m.group(1)).split(",")]
    return {i for i in items if i and not i.startswith("...")}, next((i[3:] for i in items if i.startswith("...")), None)


def declaration(src, name):
    """Source of the top-level `const name` / `function name`, or "" if there is none."""
    m = re.search(rf"^(?:export )?(?:const|function) {name}\b.*?(?=^(?:export |const |function |type |for )|\Z)",
                  src, re.S | re.M)
    return m.group(0) if m else ""


def read_through(src, component, obj):
    """Names read as `obj.name` by `component` and by every component or function it passes `obj` to,
    either as `<Child p={p}>` or as `helper(..., p)`. Those all call it `obj` too."""
    names, seen, todo = set(), set(), [component]
    while todo:
        name = todo.pop()
        body = declaration(src, name)
        if name in seen or not body:
            continue
        seen.add(name)
        names |= set(re.findall(rf"\b{obj}\.(\w+)", body))
        todo += re.findall(rf"<([A-Z]\w*)\b[^<>]*?\b{obj}=\{{{obj}\}}", body)
        todo += re.findall(rf"\b(\w+)\((?:[^()]*,\s*)?{obj}\s*[,)]", body)
    return names


def unread_props(src, component, wanted):
    """The names in `wanted` that `component` never reads."""
    props, rest = component_props(src, component)
    read = props - INJECTED
    if rest:  # the other props are forwarded as one object: follow it
        read |= read_through(src, component, rest)
    return wanted - read


@pytest.fixture(scope="module")
def src():
    return TSX.read_text()


def test_template_names_match(src):
    assert set(learnmorph_video.TEMPLATES) == set(exported_templates(src))


@pytest.mark.parametrize("template", sorted(learnmorph_video.TEMPLATES))
def test_every_prompted_prop_is_read_by_its_component(src, template):
    component = exported_templates(src).get(template)
    assert component, f"{template} is not exported from index.tsx"
    missing = unread_props(src, component, set(learnmorph_video.TEMPLATES[template]))
    assert not missing, f"{template}: the writer is told to fill {sorted(missing)} but {component} never reads them"


@pytest.mark.parametrize("template,foreign", [("bar_chart", "caption"), ("line_chart", "show_values")])
def test_chart_check_is_limited_to_that_chart(src, template, foreign):
    """`caption` and `show_values` occur in index.tsx, but in other components. The check must still flag them."""
    component = exported_templates(src)[template]
    assert unread_props(src, component, {foreign, "title"}) == {foreign}
