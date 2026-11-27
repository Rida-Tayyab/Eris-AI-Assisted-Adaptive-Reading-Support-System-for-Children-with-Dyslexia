"""tests/test_eris_lazy_import.py - eris/__init__.py's lazy public API.

eris/__init__.py exports assess / start_session / ... lazily so that importing a light
submodule (eris.error_types, eris.classifier, eris.pipeline) or eris_intervention does not
import torch. Three checks:

  1. Light imports really stay light (fresh subprocess, so this test process's own
     sys.modules - which other tests may have filled with torch - can't hide a regression).
  2. Cheap static guard, every run: each lazy name is defined at the top level of the
     module the table points it to (parsed with ast, nothing imported).
  3. SLOW, opt-in: actually resolve all six names in a fresh subprocess and check each is
     the very object its module defines. This loads torch (~10-20 s), so it is skipped
     unless ERIS_RUN_SLOW=1. Run it before merging / submission:
         ERIS_RUN_SLOW=1 python -m pytest -q tests/test_eris_lazy_import.py
"""
import ast
import os
import subprocess
import sys
from pathlib import Path

import pytest

import eris

REPO_ROOT = Path(__file__).resolve().parent.parent


def _run_python(code):
    return subprocess.run(
        [sys.executable, "-c", code], cwd=REPO_ROOT, capture_output=True, text=True,
        timeout=300,
    )


def test_light_imports_do_not_load_torch():
    code = (
        "import sys\n"
        "import eris, eris.error_types, eris.classifier, eris.pipeline, eris_intervention\n"
        "heavy = sorted(m for m in ('torch', 'transformers', 'eris.models', 'eris.service')"
        " if m in sys.modules)\n"
        "print(heavy)\n"
        "sys.exit(1 if heavy else 0)\n"
    )
    proc = _run_python(code)
    assert proc.returncode == 0, (
        f"light imports pulled in heavy modules: {proc.stdout.strip()}\n{proc.stderr}"
    )


def _top_level_names(module_name):
    path = REPO_ROOT / Path(*module_name.split(".")).with_suffix(".py")
    tree = ast.parse(path.read_text(encoding="utf-8-sig"))
    names = set()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.Assign):
            names.update(t.id for t in node.targets if isinstance(t, ast.Name))
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            names.update((a.asname or a.name).split(".")[0] for a in node.names)
    return names


def test_lazy_export_table_points_at_defined_names():
    """Cheap guard: catches a typo'd name or wrong module in _LAZY_EXPORTS without
    importing anything heavy."""
    assert eris.__all__ == list(eris._LAZY_EXPORTS)
    for name, module_name in eris._LAZY_EXPORTS.items():
        assert name in _top_level_names(module_name), (
            f"eris.{name} is mapped to {module_name}, which does not define it"
        )


def test_unknown_attribute_still_raises_attribute_error():
    with pytest.raises(AttributeError):
        eris.no_such_name  # noqa: B018


@pytest.mark.skipif(
    os.environ.get("ERIS_RUN_SLOW") != "1",
    reason="slow (imports torch); set ERIS_RUN_SLOW=1 to run",
)
def test_all_lazy_exports_resolve_to_the_real_objects():
    """The real proof the table is right: every name resolves, to the exact object its
    module defines, via both `from eris import ...` and `from eris import *`."""
    code = (
        "import importlib, eris\n"
        "from eris import *\n"
        "ns = dict(globals())\n"
        "for name, mod in eris._LAZY_EXPORTS.items():\n"
        "    real = getattr(importlib.import_module(mod), name)\n"
        "    assert getattr(eris, name) is real, (name, 'attribute')\n"
        "    assert ns[name] is real, (name, 'star-import')\n"
        "    assert callable(real), name\n"
        "from eris import assess, assess_phone_only, start_session, get_pipeline\n"
        "from eris import set_cpu_threads, get_device_info\n"
        "print('ok', len(eris._LAZY_EXPORTS))\n"
    )
    proc = _run_python(code)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert proc.stdout.strip() == "ok 6", proc.stdout
