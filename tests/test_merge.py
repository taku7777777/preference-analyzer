import importlib.util
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "merge_test", ROOT / "3-apply/merge.py")
merge = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(merge)


def test_validate_add_rejects_key_missing_from_profile():
    with pytest.raises(ValueError, match="profile.json に存在しない"):
        merge.validate_add("new", ["missing"], [{"pref_key": "known"}], {})


def test_validate_add_rejects_key_already_in_another_merge():
    merges = {"existing": {"pref_keys": ["known"]}}

    with pytest.raises(ValueError, match="既に別のマージに属する"):
        merge.validate_add("new", ["known"], [{"pref_key": "known"}], merges)
