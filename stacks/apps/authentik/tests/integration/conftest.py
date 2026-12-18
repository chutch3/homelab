from pathlib import Path

import pytest
import yaml


APP_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def authentik_compose():
    return yaml.safe_load((APP_ROOT / "docker-compose.yml").read_text())


@pytest.fixture(scope="module")
def traefik_compose():
    return yaml.safe_load((APP_ROOT.parents[1] / "reverse-proxy/docker-compose.yml").read_text())
