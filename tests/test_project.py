import importlib.util
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "project_test", ROOT / "3-apply/project.py")
project = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(project)


def test_normalize_contexts_splits_mixed_separators():
    contexts = ["Design,workflow", "a / DESIGN", "workflow|x", "A、 y z"]

    assert project.normalize_contexts(contexts) == ["design", "workflow", "a"]


def test_normalize_contexts_deduplicates_case_insensitively():
    assert project.normalize_contexts(["Docs", "docs, DOCS"]) == ["docs"]


def test_normalize_contexts_excludes_global_but_keeps_other_contexts():
    assert project.normalize_contexts(
        ["global,workflow", "GLOBAL / docs"]) == ["workflow", "docs"]


def test_normalize_contexts_keeps_top_three_by_frequency_then_first_seen():
    contexts = ["first,second,third,fourth", "third fourth", "second", "fourth"]

    assert project.normalize_contexts(contexts) == ["fourth", "second", "third"]


def test_render_block_omits_context_when_normalization_removes_global():
    block = project.render_block([{
        "status": "confirmed",
        "dim": "process",
        "statement": "小さく進める",
        "contexts": [" GLOBAL ", "global"],
    }])

    assert "- 小さく進める\n" in block
    assert "（global）" not in block
