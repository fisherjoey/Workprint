"""Réglages communs aux tests."""

import pytest


@pytest.fixture(autouse=True)
def no_real_browser(monkeypatch):
    """Les tests ne lisent jamais le cache d'icônes des navigateurs de la machine."""
    from workprint_server import favicons

    monkeypatch.setattr(favicons, "sources", lambda: [])


@pytest.fixture(autouse=True, scope="session")
def no_real_ceiling():
    """Une limite de niveau posée sur la machine ne change pas le résultat des tests."""
    from workprint_server import config

    with pytest.MonkeyPatch.context() as m:
        m.delenv(config.LEVEL_ENV, raising=False)
        m.setattr(config, "POLICY_KEY", r"SOFTWARE\Policies\Workprint-tests")
        yield
