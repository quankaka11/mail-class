from __future__ import annotations

from pathlib import Path

import pytest

from classifier.chantiers import ChantierIndex, ensure_structure, load_rules
from config import BASE_DIR, Settings
from scripts.sample_data import MOCK_CHANTIERS


@pytest.fixture
def chantiers_root(tmp_path: Path) -> Path:
    root = tmp_path / "onedrive"
    ensure_structure(root, MOCK_CHANTIERS)
    return root


@pytest.fixture
def index() -> ChantierIndex:
    aliases, stop = load_rules(BASE_DIR / "rules" / "aliases.yaml")
    return ChantierIndex(MOCK_CHANTIERS, aliases, stop)


@pytest.fixture
def make_settings(tmp_path: Path, chantiers_root: Path):
    def _make(**overrides) -> Settings:
        values = dict(
            chantiers_root=chantiers_root,
            local_inbox_dir=tmp_path / "inbox",
            data_dir=tmp_path / "data",
            mail_source="local",
            auth_disabled=True,
            poll_interval_min=0,
            app_base_url="http://localhost:5000",
            compose_profiles="",
        )
        values.update(overrides)
        return Settings(_env_file=None, **values)
    return _make
