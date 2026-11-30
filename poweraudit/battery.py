"""Parse ``powercfg /batteryreport`` HTML into structured data."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Optional

_TAG = re.compile(r"<[^>]+>")
_LABEL_PAIR = re.compile(
    r'<td>\s*<span class="label">\s*(.*?)\s*</span>\s*</td>\s*<td>(.*?)</td>',
    re.S,
)
_SECTION = re.compile(r"<h2>(.*?)</h2>(.*?)(?=<h2>|$)", re.S)
_ROW = re.compile(r'<tr class="[^"]*">(.*?)</tr>', re.S)


def _text(raw: str) -> str:
    from html import unescape

    return re.sub(r"\s+", " ", unescape(_TAG.sub(" ", raw))).strip()


def _int(raw: str) -> Optional[int]:
    digits = re.sub(r"[^\d]", "", raw)
    return int(digits) if digits else None


def _cell(row: str, css: str) -> str:
    match = re.search(rf'<td class="{css}"[^>]*>(.*?)</td>', row, re.S)
    return _text(match.group(1)) if match else ""


@dataclass
class CapacityPoint:
    start: Optional[date]
    end: Optional[date]
    full_charge: int
    design: int

    @property
    def health(self) -> float:
        return 100.0 * self.full_charge / self.design if self.design else 0.0


@dataclass
class UsageRecord:
    when: Optional[datetime]
    state: str
    source: str
    percent: Optional[int]
    charge: Optional[int]


@dataclass
class DrainSpike:
    start: UsageRecord
    end: UsageRecord
    minutes: float
    drop: int

    @property
    def per_hour(self) -> float:
        return 60.0 * self.drop / self.minutes if self.minutes > 0 else 0.0


@dataclass
class BatteryReport:
    name: str = ""
    manufacturer: str = ""
    serial: str = ""
    chemistry: str = ""
    design_capacity: int = 0
    full_charge_capacity: int = 0
    cycle_count: int = 0
    history: list[CapacityPoint] = field(default_factory=list)
    usage: list[UsageRecord] = field(default_factory=list)

    @property
    def health(self) -> float:
        if not self.design_capacity:
            return 0.0
        return 100.0 * self.full_charge_capacity / self.design_capacity

    @property
    def wear(self) -> float:
        return max(0.0, 100.0 - self.health)

    @property
    def lost_mwh(self) -> int:
        return max(0, self.design_capacity - self.full_charge_capacity)

    def deep_discharges(self, threshold: int = 5) -> list[UsageRecord]:
        return [
            record
            for record in self.usage
            if record.percent is not None
            and record.percent <= threshold
            and record.source.lower().startswith("battery")
        ]

    def deep_discharge_days(self, threshold: int = 5) -> dict[date, int]:
        days: dict[date, int] = {}
        for record in self.deep_discharges(threshold):
            if record.when is None:
                continue
            day = record.when.date()
            days[day] = days.get(day, 0) + 1
        return days

    def drain_spikes(self, min_drop: int = 15, limit: int = 6) -> list[DrainSpike]:
        """Consecutive on-battery records whose charge fell fast."""
        spikes: list[DrainSpike] = []
        ordered = [r for r in self.usage if r.when and r.percent is not None]
        for before, after in zip(ordered, ordered[1:]):
            if "battery" not in before.source.lower():
                continue
            if "battery" not in after.source.lower():
                continue
            drop = before.percent - after.percent
            minutes = (after.when - before.when).total_seconds() / 60.0
            if drop >= min_drop and minutes > 0:
                spikes.append(DrainSpike(before, after, minutes, drop))
        spikes.sort(key=lambda s: s.per_hour, reverse=True)
        return spikes[:limit]

    def monthly_loss(self) -> Optional[float]:
        """Average mWh of full-charge capacity lost per month, newest history."""
        points = [p for p in self.history if p.start and p.end]
        if len(points) < 2:
            return None
        first, last = points[0], points[-1]
        span_days = (last.end - first.start).days
        if span_days <= 0:
            return None
        lost = first.full_charge - last.full_charge
        return 30.0 * lost / span_days if lost > 0 else 0.0


def _sections(html: str) -> dict[str, str]:
    return {_text(name).lower(): body for name, body in _SECTION.findall(html)}


def _parse_capacity_history(body: str) -> list[CapacityPoint]:
    points: list[CapacityPoint] = []
    for row in _ROW.findall(body):
        period = _cell(row, "dateTime")
        if not period:
            continue
        span = re.findall(r"\d{4}-\d{2}-\d{2}", period)
        capacities = re.findall(r'<td class="mw">(.*?)</td>', row, re.S)
        if len(capacities) < 2:
            continue
        full = _int(_text(capacities[0]))
        design = _int(_text(capacities[1]))
        if full is None or design is None:
            continue
        points.append(
            CapacityPoint(
                start=date.fromisoformat(span[0]) if span else None,
                end=date.fromisoformat(span[-1]) if len(span) > 1 else None,
                full_charge=full,
                design=design,
            )
        )
    return points


def _parse_usage(body: str) -> list[UsageRecord]:
    records: list[UsageRecord] = []
    last_day: Optional[date] = None
    for row in _ROW.findall(body):
        stamp = _cell(row, "dateTime")
        if not stamp:
            continue
        when: Optional[datetime] = None
        day_match = re.search(r"\d{4}-\d{2}-\d{2}", stamp)
        time_match = re.search(r"\d{2}:\d{2}:\d{2}", stamp)
        if day_match:
            last_day = date.fromisoformat(day_match.group(0))
        if last_day and time_match:
            when = datetime.fromisoformat(f"{last_day.isoformat()}T{time_match.group(0)}")
        percent = _int(_cell(row, "percent"))
        charge = _int(_cell(row, "mw"))
        if percent is None and charge is None:
            continue
        records.append(
            UsageRecord(
                when=when,
                state=_cell(row, "state"),
                source=_cell(row, "acdc"),
                percent=percent,
                charge=charge,
            )
        )
    return records


def parse(html: str) -> BatteryReport:
    sections = _sections(html)
    report = BatteryReport()

    installed = sections.get("installed batteries", "")
    fields = {
        _text(key).upper(): _text(value) for key, value in _LABEL_PAIR.findall(installed)
    }
    report.name = fields.get("NAME", "")
    report.manufacturer = fields.get("MANUFACTURER", "")
    report.serial = fields.get("SERIAL NUMBER", "")
    report.chemistry = fields.get("CHEMISTRY", "")
    report.design_capacity = _int(fields.get("DESIGN CAPACITY", "")) or 0
    report.full_charge_capacity = _int(fields.get("FULL CHARGE CAPACITY", "")) or 0
    report.cycle_count = _int(fields.get("CYCLE COUNT", "")) or 0

    report.history = _parse_capacity_history(sections.get("battery capacity history", ""))
    report.usage = _parse_usage(sections.get("recent usage", ""))
    return report


def load(path: str | Path) -> BatteryReport:
    return parse(Path(path).read_text(encoding="utf-8", errors="replace"))
