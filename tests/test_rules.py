import json
from pathlib import Path

import pytest

from poweraudit import battery, fix, report, rules
from poweraudit.powercfg import Setting, Scheme, parse_dump

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(scope="module")
def scheme():
    return parse_dump((FIXTURES / "powercfg_q.txt").read_text(encoding="utf-8"))[0]


def test_finds_min_processor_state_on_ac(scheme):
    findings = rules.evaluate(scheme)
    ids = {(f.rule.id, f.phase) for f in findings}
    assert ("cpu-min-ac", "AC") in ids
    assert ("cpu-min-dc", "DC") not in ids


def test_finds_critical_battery_level(scheme):
    findings = [f for f in rules.evaluate(scheme) if f.rule.id == "critical-level"]
    assert len(findings) == 2
    assert findings[0].fix_value == 5


def test_finds_pcie_aspm_on_both(scheme):
    findings = [f for f in rules.evaluate(scheme) if f.rule.id == "pcie-aspm"]
    assert {f.phase for f in findings} == {"AC", "DC"}


def test_passing_rules_are_quiet(scheme):
    findings = rules.evaluate(scheme)
    assert not any(f.rule.id == "usb-suspend" for f in findings)
    assert not any(f.rule.id == "critical-action" for f in findings)
    assert not any(f.rule.id == "cpu-max" for f in findings)


def test_findings_are_sorted_by_severity(scheme):
    findings = rules.evaluate(scheme)
    ranks = [f.rule.severity.rank for f in findings]
    assert ranks == sorted(ranks)


def test_fixes_produce_writable_actions(scheme):
    actions = rules.fixes(scheme)
    assert actions
    assert all(len(action) == 4 for action in actions)
    assert any(action[1] == rules.PROCTHROTTLEMIN and action[2] == 5 for action in actions)


def test_cross_check_flags_dim_above_normal(scheme):
    notes = rules.cross_checks(scheme)
    assert any(note.id == "dim-above-normal" for note in notes)


def test_missing_setting_is_skipped():
    empty = Scheme(guid="x", name="empty")
    assert rules.evaluate(empty) == []


def _capped(scheme, value: int) -> Scheme:
    for setting in scheme.settings:
        if setting.alias == "PROCTHROTTLEMAX" or setting.name.startswith(
            "Maximum processor state"
        ):
            setting.ac = value
            setting.dc = value
    return scheme


def test_cool_accepts_a_deliberate_cap(scheme):
    capped = _capped(scheme, 85)
    assert any(f.rule.id == "cpu-max" for f in rules.evaluate(capped))
    assert not any(f.rule.id == "cpu-max" for f in rules.evaluate(capped, cool=True))
    assert not any(a[1] == rules.PROCTHROTTLEMAX for a in rules.fixes(capped, cool=True))


def test_cool_still_flags_everything_else(scheme):
    capped = _capped(scheme, 85)
    plain = {f.rule.id for f in rules.evaluate(capped)}
    cool = {f.rule.id for f in rules.evaluate(capped, cool=True)}
    assert cool == plain - {"cpu-max"}


def test_cool_notes_report_the_cap(scheme):
    capped = _capped(scheme, 85)
    notes = rules.cool_notes(capped)
    assert len(notes) == 1
    assert "85%" in notes[0].detail
    assert rules.cool_notes(Scheme(guid="x", name="empty")) == []


def test_target_comparisons():
    assert rules.Target("eq", 3).ok(3)
    assert not rules.Target("eq", 3).ok(4)
    assert rules.Target("max", 3).ok(2)
    assert not rules.Target("max", 3).ok(4)
    assert rules.Target("min", 3).ok(4)
    assert not rules.Target("min", 3).ok(2)


def test_battery_advisories():
    pack = battery.load(FIXTURES / "battery-report.html")
    notes = rules.battery_advisories(pack)
    ids = {note.id for note in notes}
    assert "health-low" in ids
    assert "deep-discharge" in ids
    assert "drain-spike" in ids


def test_backup_roundtrip(scheme, tmp_path):
    backup = fix.capture(scheme)
    path = backup.save(tmp_path / "backup.json")
    loaded = fix.Backup.load(path)
    assert loaded.scheme_guid == scheme.guid
    assert len(loaded.values) == len(scheme.settings)
    assert loaded.values[0].subgroup == scheme.settings[0].subgroup_guid


def test_report_json(scheme):
    pack = battery.load(FIXTURES / "battery-report.html")
    findings = rules.evaluate(scheme)
    notes = rules.cross_checks(scheme)
    payload = json.loads(report.to_json(scheme, findings, notes, battery=pack))
    assert payload["scheme"]["guid"] == scheme.guid
    assert payload["battery"]["cycle_count"] == 529
    assert payload["battery"]["health_percent"] == pytest.approx(76.31, abs=0.01)
    assert payload["findings"][0]["severity"] in {"critical", "high", "medium", "low"}


def test_report_text_renders(scheme):
    findings = rules.evaluate(scheme)
    text = report.render_audit(scheme, findings, rules.cross_checks(scheme), colour=False)
    assert "High performance" in text
    assert "Minimum processor state" in text
    assert "\033[" not in text


def test_format_helpers():
    assert rules.pct(5) == "5%"
    assert rules.seconds(0) == "never"
    assert rules.seconds(600) == "10m"
    assert rules.seconds(90) == "1m 30s"
    assert rules.seconds(45) == "45s"
