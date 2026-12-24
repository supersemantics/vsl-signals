"""One install gives all three layers."""
import re
import subprocess
import sys
import tomllib
from pathlib import Path

import vsl_signals

ROOT = Path(__file__).parents[1]


def test_everything_comes_from_one_import():
    from vsl_signals import cluster, field, node
    for layer in (node, field, cluster):
        assert all(getattr(vsl_signals, name) is getattr(layer, name) for name in layer.__all__)


def test_the_version_is_the_same_everywhere():
    version = tomllib.loads((ROOT / "pyproject.toml").read_text("utf-8"))["project"]["version"]
    assert vsl_signals.__version__ == version
    assert f"Version {version} " in (ROOT / "README.md").read_text("utf-8")
    assert f"## {version}" in (ROOT / "CHANGELOG.md").read_text("utf-8")


def test_no_layer_uses_the_one_outside_it():
    outside = {"node": "field|cluster", "field": "cluster"}
    for layer, others in outside.items():
        for file in (ROOT / "src" / "vsl_signals" / layer).glob("*.py"):
            assert not re.search(rf"^\s*(from|import) .*vsl_signals\.({others})", file.read_text("utf-8"), re.M), file


def test_links_between_the_pages_work():
    for page in [*ROOT.glob("*.md"), *(ROOT / "docs").rglob("*.md")]:
        for link in re.findall(r"\]\((?!https?:)([^)#]+)", page.read_text("utf-8")):
            assert (page.parent / link).exists(), f"{page.name}: {link}"


def test_the_commands_start():
    for name, module in (("signals-check", "vsl_signals.node.check"), ("signals-approve", "vsl_signals.node.approval"), ("signals-hub", "vsl_signals.cluster.hub")):
        done = subprocess.run([sys.executable, "-m", module, "--help"], capture_output=True, text=True, timeout=60)
        assert name in done.stdout and "Traceback" not in done.stderr, done.stderr
