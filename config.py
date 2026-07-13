"""蓄積データの置き場所を一元解決する（DRY）。

解決順:
  1. 環境変数 PREF_ANALYZER_DATA（明示指定・最優先）
  2. 既定: <repo>/data（リポジトリ直下。運用安定までは場所を明確に管理する方針）

運用が安定したら PREF_ANALYZER_DATA=~/.preference-analyzer 等に切り替えるだけで移設できる。
"""
import os

def repo_root():
    return os.path.dirname(os.path.abspath(__file__))

def data_dir():
    d = os.environ.get("PREF_ANALYZER_DATA") or os.path.join(repo_root(), "data")
    d = os.path.expanduser(d)
    os.makedirs(d, exist_ok=True)
    return d

def data_path(name):
    return os.path.join(data_dir(), name)
