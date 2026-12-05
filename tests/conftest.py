from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from classifier.chantiers import ChantierIndex, load_rules
from config import BASE_DIR, Settings
from scripts.sample_data import MOCK_CHANTIERS


@pytest.fixture
def chantiers_file(tmp_path: Path) -> Path:
    """Liste de chantiers de test (indépendante de rules/chantiers.yaml, que l'on remplira avec la vraie liste)."""
    path = tmp_path / "chantiers.yaml"
    path.write_text(yaml.safe_dump({"chantiers": MOCK_CHANTIERS}, allow_unicode=True), encoding="utf-8")
    return path


@pytest.fixture
def index() -> ChantierIndex:
    aliases, stop = load_rules(BASE_DIR / "rules" / "aliases.yaml")
    return ChantierIndex(MOCK_CHANTIERS, aliases, stop)


@pytest.fixture
def make_settings(tmp_path: Path, chantiers_file: Path):
    def _make(**overrides) -> Settings:
        values = dict(
            chantiers_file=chantiers_file,
            local_inbox_dir=tmp_path / "inbox",
            data_dir=tmp_path / "data",
            mail_source="local",
            auth_disabled=True,
            poll_interval_min=0,
            app_base_url="http://localhost:5000",
            compose_profiles="",
            google_client_id="",
            google_client_secret="",
        )
        values.update(overrides)
        return Settings(_env_file=None, **values)
    return _make
