import pytest

from rehearsal import AuthentikLab


@pytest.fixture(scope="session")
def authentik_lab():
    with AuthentikLab() as lab:
        yield lab
