import sys
from copy import deepcopy
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


@pytest.fixture
def seed_with_dev_parts(monkeypatch):
    from app.sffwiki_adapter import load_seed
    from fixtures_dev_parts import DEV_PARTS

    def load_test_seed():
        seed = load_seed()
        seed["parts"].extend(deepcopy(DEV_PARTS))
        return seed

    monkeypatch.setattr("app.sffwiki_adapter.load_seed", load_test_seed)
