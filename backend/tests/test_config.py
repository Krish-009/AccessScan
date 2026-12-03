"""Settings read from the environment (config.py)."""

import pytest

from accessscan.config import (
    DEFAULT_FRONTEND_ORIGIN,
    DEFAULT_SCAN_RATE_LIMIT,
    FRONTEND_ORIGINS_ENV,
    SCAN_RATE_LIMIT_ENV,
    TRUSTED_PROXY_HOPS_ENV,
    Settings,
)


def test_an_empty_environment_gives_the_defaults():
    settings = Settings.from_env({})
    assert settings.frontend_origins == (DEFAULT_FRONTEND_ORIGIN,)
    assert settings.scan_rate_limit == DEFAULT_SCAN_RATE_LIMIT
    assert settings.trusted_proxy_hops == 0  # X-Forwarded-For is ignored unless opted in


def test_blank_values_mean_the_default():
    blank = {FRONTEND_ORIGINS_ENV: " ", SCAN_RATE_LIMIT_ENV: "", TRUSTED_PROXY_HOPS_ENV: "  "}
    assert Settings.from_env(blank) == Settings()


def test_values_are_read_from_the_environment():
    settings = Settings.from_env(
        {
            FRONTEND_ORIGINS_ENV: "https://accessscan.example, http://localhost:3000/",
            SCAN_RATE_LIMIT_ENV: "30",
            TRUSTED_PROXY_HOPS_ENV: "1",
        }
    )
    # The trailing slash is dropped: a browser's Origin header never has one.
    assert settings.frontend_origins == ("https://accessscan.example", "http://localhost:3000")
    assert settings.scan_rate_limit == 30
    assert settings.trusted_proxy_hops == 1


@pytest.mark.parametrize(
    "origins",
    [
        "*",  # the spec restricts CORS to the front end
        "https://*.example.com",
        "accessscan.example",  # no scheme
        "ftp://accessscan.example",
        "https://accessscan.example/app",  # an origin has no path
        "https://accessscan.example?x=1",
        "https://user@accessscan.example",
        " , ,",  # nothing listed
    ],
)
def test_anything_but_plain_origins_is_refused(origins):
    with pytest.raises(ValueError, match=FRONTEND_ORIGINS_ENV):
        Settings.from_env({FRONTEND_ORIGINS_ENV: origins})


@pytest.mark.parametrize(
    ("name", "raw"),
    [
        (SCAN_RATE_LIMIT_ENV, "ten"),
        (SCAN_RATE_LIMIT_ENV, "0"),  # a limit of 0 would refuse every scan
        (SCAN_RATE_LIMIT_ENV, "2.5"),
        (TRUSTED_PROXY_HOPS_ENV, "-1"),
        (TRUSTED_PROXY_HOPS_ENV, "one"),
    ],
)
def test_bad_numbers_are_refused_by_name(name, raw):
    with pytest.raises(ValueError, match=name):
        Settings.from_env({name: raw})
