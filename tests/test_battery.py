from pathlib import Path

import pytest

from poweraudit import battery

FIXTURE = Path(__file__).parent / "fixtures" / "battery-report.html"


@pytest.fixture(scope="module")
def pack():
    return battery.load(FIXTURE)


def test_identity(pack):
    assert pack.name == "X421-35"
    assert pack.chemistry == "LiP"


def test_capacities(pack):
    assert pack.design_capacity == 42067
    assert pack.full_charge_capacity == 32101
    assert pack.cycle_count == 529
    assert pack.lost_mwh == 9966


def test_health(pack):
    assert pack.health == pytest.approx(76.31, abs=0.01)
    assert pack.wear == pytest.approx(23.69, abs=0.01)


def test_capacity_history(pack):
    assert len(pack.history) == 3
    assert pack.history[-1].full_charge == 32101
    assert pack.history[0].health == pytest.approx(85.0, abs=0.1)


def test_monthly_loss(pack):
    loss = pack.monthly_loss()
    assert loss is not None
    assert 200 < loss < 400


def test_usage_timestamps(pack):
    assert len(pack.usage) == 5
    first = pack.usage[0]
    assert first.when is not None
    assert first.when.year == 2026
    assert first.when.hour == 22
    assert first.source == "Battery"
    assert first.percent == 79


def test_deep_discharges(pack):
    deep = pack.deep_discharges(threshold=5)
    assert len(deep) == 2
    assert pack.deep_discharge_days() == {
        deep[0].when.date(): 1,
        deep[1].when.date(): 1,
    }


def test_drain_spike(pack):
    spikes = pack.drain_spikes(min_drop=15)
    assert spikes
    worst = spikes[0]
    assert worst.drop == 24
    assert worst.minutes == pytest.approx(19.08, abs=0.1)
    assert worst.per_hour > 70


def test_missing_sections_do_not_crash():
    report = battery.parse("<html><body><h2>Installed batteries</h2><table></table></body></html>")
    assert report.design_capacity == 0
    assert report.health == 0.0
    assert report.history == []
    assert report.usage == []
