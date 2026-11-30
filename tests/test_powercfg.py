from pathlib import Path

import pytest

from poweraudit import powercfg

FIXTURE = Path(__file__).parent / "fixtures" / "powercfg_q.txt"


@pytest.fixture(scope="module")
def scheme():
    return powercfg.parse_dump(FIXTURE.read_text(encoding="utf-8"))[0]


def test_parses_one_scheme(scheme):
    assert scheme.guid == "8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c"
    assert scheme.name == "High performance"


def test_settings_have_subgroups(scheme):
    assert scheme.settings
    assert all(setting.subgroup_guid for setting in scheme.settings)
    assert all(setting.name for setting in scheme.settings)


def test_min_processor_state(scheme):
    setting = scheme.find("PROCTHROTTLEMIN")
    assert setting is not None
    assert (setting.ac, setting.dc) == (100, 5)
    assert setting.units == "%"
    assert setting.maximum == 100


def test_max_processor_state_is_not_leaked(scheme):
    setting = scheme.find("PROCTHROTTLEMAX")
    assert setting is not None
    assert (setting.ac, setting.dc) == (100, 100)


def test_seconds_setting(scheme):
    setting = scheme.find("STANDBYIDLE")
    assert setting is not None
    assert setting.units == "Seconds"
    assert (setting.ac, setting.dc) == (600, 240)


def test_enum_setting_values(scheme):
    wake = scheme.find("RTCWAKE")
    assert wake is not None
    assert (wake.ac, wake.dc) == (1, 0)

    aspm = scheme.find("ASPM")
    assert aspm is not None
    assert (aspm.ac, aspm.dc) == (0, 0)


def test_battery_settings(scheme):
    low = scheme.find("BATLEVELLOW")
    crit = scheme.find("BATLEVELCRIT")
    reserve = scheme.find("f3c5027d-cd16-4930-aa6b-90db844a8f00")
    assert low is not None and crit is not None and reserve is not None
    assert low.dc == 6
    assert crit.dc == 2
    assert reserve.dc == 4


def test_by_subgroup(scheme):
    sleep_settings = scheme.by_subgroup("238c9fa8-0aad-41ed-83f4-97be242c8f20")
    assert len(sleep_settings) >= 4


def test_parse_empty_dump():
    assert powercfg.parse_dump("") == []


def test_lookup_is_case_insensitive(scheme):
    assert scheme.find("procthrottlemin") is not None
