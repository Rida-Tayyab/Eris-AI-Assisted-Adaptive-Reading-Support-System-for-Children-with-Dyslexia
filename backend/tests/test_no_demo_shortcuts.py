"""SCRUM-192: the real app never imports the dev tool in backend/demo/ (its database reset and
seeded child stay there)."""
import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
# The backend app and the packages it imports.
PRODUCT = ("backend/app", "eris", "eris_assessment", "eris_intervention")


def _imported(source: str) -> list[str]:
    names = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            names += [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            names += [f"{node.module or ''}.{alias.name}" for alias in node.names]
    return names


def _is_demo(name: str) -> bool:
    return "demo" in name.split(".")


def test_the_product_code_never_imports_the_demo_tool():
    files = [path for folder in PRODUCT for path in (ROOT / folder).rglob("*.py")]
    assert any(path.name == "main.py" for path in files)
    found = [
        (path.relative_to(ROOT).as_posix(), name)
        for path in files
        for name in _imported(path.read_text(encoding="utf-8-sig"))
        if _is_demo(name)
    ]
    assert found == []


def test_the_check_sees_every_way_of_importing_it():
    for line in ("import demo", "from demo import web_app", "from backend import demo",
                 "from demo.reading_session import seed_demo_child"):
        assert any(map(_is_demo, _imported(line))), line
