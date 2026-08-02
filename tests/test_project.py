import importlib.util
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "project_test", ROOT / "3-apply/project.py")
project = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(project)


def _pref(key, status="confirmed", contexts=None):
    return {
        "pref_key": key,
        "status": status,
        "dim": "process",
        "statement": f"original {key}",
        "contexts": contexts or ["global"],
    }


def _merge(keys, statement="merged statement", dim="process"):
    return {"cluster": {"pref_keys": keys, "statement": statement, "dim": dim}}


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


def test_render_block_collapses_merge_members_into_one_line():
    prefs = [_pref("first"), _pref("second")]

    block = project.render_block(prefs, _merge(["first", "second"]))

    assert block.count("- merged statement") == 1
    assert "original first" not in block
    assert "original second" not in block


def test_render_block_merges_remaining_confirmed_member():
    prefs = [_pref("first"), _pref("second", status="needs_review")]

    block = project.render_block(prefs, _merge(["first", "second"]))

    assert "- merged statement" in block
    assert "original first" not in block
    assert "original second" not in block


def test_render_block_omits_merge_when_all_members_need_review():
    prefs = [
        _pref("first", status="needs_review"),
        _pref("second", status="needs_review"),
    ]

    block = project.render_block(prefs, _merge(["first", "second"]))

    assert "merged statement" not in block
    assert "original first" not in block
    assert "original second" not in block


def test_load_merges_and_render_are_backward_compatible_without_file(tmp_path, monkeypatch):
    monkeypatch.setenv("PREF_ANALYZER_DATA", str(tmp_path))

    assert project.load_merges() == {}
    assert "original standalone" in project.render_block([_pref("standalone")])


def test_merged_contexts_are_combined_then_normalized():
    prefs = [
        _pref("first", contexts=["docs", "workflow|docs"]),
        _pref("second", contexts=["workflow,design", "global"]),
    ]

    block = project.render_block(prefs, _merge(["first", "second"]))

    assert "- merged statement（docs,workflow,design）" in block
