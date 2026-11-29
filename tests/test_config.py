import pytest

from price_tracker.config import Config, ConfigError, load_config


def write(tmp_path, text):
    path = tmp_path / "config.toml"
    path.write_text(text, encoding="utf-8")
    return path


def test_defaults_without_file():
    cfg = load_config(None)
    assert cfg == Config()
    assert cfg.max_retries == 3


def test_reads_values_from_toml(tmp_path):
    path = write(
        tmp_path,
        '[site]\nurl = "https://example.test/"\nmax_pages = 7\n'
        '[request]\ndelay_seconds = 2\nmax_retries = 1\nuser_agent = "bot/1.0 (me@example.test)"\n'
        '[output]\nfile = "out.xlsx"\n',
    )

    cfg = load_config(path)

    assert cfg.url == "https://example.test/"
    assert cfg.max_pages == 7
    assert cfg.delay_seconds == 2.0
    assert cfg.max_retries == 1
    assert cfg.user_agent == "bot/1.0 (me@example.test)"
    assert cfg.output == "out.xlsx"


def test_arguments_override_file_and_none_is_ignored(tmp_path):
    path = write(tmp_path, "[site]\nmax_pages = 7\n")

    cfg = load_config(path, {"max_pages": 2, "url": None})

    assert cfg.max_pages == 2
    assert cfg.url == Config().url


def test_project_config_file_is_valid():
    from main import DEFAULT_CONFIG

    cfg = load_config(DEFAULT_CONFIG)
    assert cfg.max_retries == 3
    assert cfg.output.endswith(".xlsx")


@pytest.mark.parametrize(
    "overrides",
    [
        {"url": "ftp://x"},
        {"url": "books.toscrape.com"},
        {"max_pages": 0},
        {"max_pages": "abc"},
        {"max_pages": 2.5},
        {"delay_seconds": -1},
        {"delay_seconds": float("nan")},
        {"delay_seconds": float("inf")},
        {"timeout_seconds": 0},
        {"timeout_seconds": float("nan")},
        {"max_retries": 11},
        {"user_agent": "   "},
        {"output": "report.csv"},
    ],
)
def test_invalid_values_raise_config_error(overrides):
    with pytest.raises(ConfigError):
        load_config(None, overrides)


def test_missing_file_raises(tmp_path):
    with pytest.raises(ConfigError, match="ไม่พบไฟล์"):
        load_config(tmp_path / "nope.toml")


def test_broken_toml_raises(tmp_path):
    with pytest.raises(ConfigError, match="อ่านไม่ได้"):
        load_config(write(tmp_path, "[site\nurl = "))
