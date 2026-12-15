"""설치본에는 CA1 조사 원본과 scripts가 들어가지 않는다."""
import shutil
import subprocess
import sys

from meal.places import ROOT


def test_desktop_modules_import_without_survey_files(tmp_path):
    # 실제 self-check처럼 새로운 인터프리터에서 meal의 각 모듈을 불러온다.
    package = tmp_path / "meal"
    shutil.copytree(ROOT / "meal", package, ignore=shutil.ignore_patterns("__pycache__"))
    modules = sorted(f"meal.{p.stem}" for p in package.glob("*.py") if p.stem not in {"__main__", "__init__"})
    code = """
import importlib
import sys
from pathlib import Path
import meal

assert Path(meal.__file__).resolve().parent == Path.cwd() / "meal"
for name in sys.argv[1:]:
    importlib.import_module(name)
"""
    subprocess.run([sys.executable, "-B", "-c", code, *modules], cwd=tmp_path, check=True)
