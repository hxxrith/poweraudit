"""Terminal and JSON rendering."""

from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict
from typing import Iterable, Sequence

from .battery import BatteryReport
from .rules import Finding, Note, Severity
from .powercfg import Scheme

RESET = "\033[0m"
DIM = "\033[2m"
BOLD = "\033[1m"
COLOURS = {
    Severity.CRITICAL: "\033[1;31m",
    Severity.HIGH: "\033[1;33m",
    Severity.MEDIUM: "\033[0;36m",
    Severity.LOW: "\033[0;37m",
}
SEVERITY_LABEL = {
    Severity.CRITICAL: "CRIT ",
    Severity.HIGH: "HIGH ",
    Severity.MEDIUM: "MED  ",
    Severity.LOW: "LOW  ",
}


class Painter:
    def __init__(self, enabled: bool) -> None:
        self.enabled = enabled

    def __call__(self, text: str, code: str) -> str:
        if not self.enabled:
            return text
        return f"{code}{text}{RESET}"


def use_colour(stream=None) -> bool:
    stream = stream or sys.stdout
    if os.environ.get("NO_COLOR"):
        return False
    if os.environ.get("FORCE_COLOR"):
        return True
    return bool(getattr(stream, "isatty", lambda: False)())


def _wrap(text: str, width: int) -> list[str]:
    words = text.split()
    lines: list[str] = []
    current = ""
    for word in words:
        if not current:
            current = word
        elif len(current) + 1 + len(word) <= width:
            current += " " + word
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines


def _bar(fraction: float, width: int = 28) -> str:
    filled = max(0, min(width, round(fraction * width)))
    return "#" * filled + "." * (width - filled)


def render_audit(
    scheme: Scheme,
    findings: Sequence[Finding],
    notes: Sequence[Note],
    *,
    colour: bool = True,
) -> str:
    paint = Painter(colour)
    out: list[str] = []

    out.append(paint("Power scheme", BOLD) + f"  {scheme.name}  {paint(scheme.guid, DIM)}")
    out.append(
        f"Settings read: {len(scheme.settings)}    "
        f"Findings: {len(findings)}    Notes: {len(notes)}"
    )
    out.append("")

    if findings:
        width_title = max(len(f.rule.title) for f in findings)
        width_actual = max(len(f.describe_actual()) for f in findings)
        width_target = max(len(f.describe_target()) for f in findings)
        out.append(
            f"{'SEV':5}  {'SETTING':<{width_title}}  {'':2}  "
            f"{'NOW':>{width_actual}}  {'SHOULD':>{width_target}}"
        )
        out.append("-" * (5 + 2 + width_title + 4 + width_actual + 2 + width_target))
        for finding in findings:
            tint = COLOURS[finding.rule.severity]
            out.append(
                f"{paint(SEVERITY_LABEL[finding.rule.severity], tint)}  "
                f"{finding.rule.title:<{width_title}}  {finding.phase}  "
                f"{paint(f'{finding.describe_actual():>{width_actual}}', tint)}  "
                f"{finding.describe_target():>{width_target}}"
            )
        out.append("")
        out.append(paint("Why each one matters", BOLD))
        seen: set[str] = set()
        for finding in findings:
            if finding.rule.id in seen:
                continue
            seen.add(finding.rule.id)
            out.append(f"  {paint(finding.rule.title, BOLD)}")
            for line in _wrap(finding.rule.why, 76):
                out.append(f"    {line}")
    else:
        out.append("No rule violations. This scheme is already tuned.")

    if notes:
        out.append("")
        out.append(paint("Notes", BOLD))
        for note in notes:
            tint = COLOURS[note.severity]
            out.append(f"  {paint(SEVERITY_LABEL[note.severity], tint)} {note.title}")
            for line in _wrap(note.detail, 74):
                out.append(f"        {line}")

    return "\n".join(out)


def render_battery(report: BatteryReport, notes: Sequence[Note], *, colour: bool = True) -> str:
    paint = Painter(colour)
    out: list[str] = []

    name = report.name or "battery"
    out.append(paint(f"{name}", BOLD) + f"  {report.manufacturer} {report.chemistry}".rstrip())
    out.append("")
    health = report.health
    out.append(f"  design capacity   {report.design_capacity:>10,} mWh")
    out.append(f"  full charge now   {report.full_charge_capacity:>10,} mWh")
    out.append(f"  lost              {report.lost_mwh:>10,} mWh")
    out.append(f"  cycle count       {report.cycle_count:>10,}")
    tint = COLOURS[Severity.HIGH] if health < 80 else COLOURS[Severity.MEDIUM]
    out.append(f"  health            {paint(f'{health:6.1f}%', tint)}  {_bar(health / 100)}")

    loss = report.monthly_loss()
    if loss is not None:
        out.append(f"  trend             {loss:6.0f} mWh lost per month")

    days = report.deep_discharge_days()
    if days:
        out.append("")
        out.append(paint("Deep discharges (at or below 5%)", BOLD))
        for day in sorted(days):
            out.append(f"  {day}  {days[day]}x")

    spikes = report.drain_spikes()
    if spikes:
        out.append("")
        out.append(paint("Fastest discharge while on battery", BOLD))
        out.append(f"  {'WHEN':17} {'FROM':>5} {'TO':>5} {'MIN':>6} {'%/h':>6}  STATE")
        for spike in spikes:
            when = spike.start.when.strftime("%m-%d %H:%M") if spike.start.when else "?"
            out.append(
                f"  {when:17} {spike.start.percent:4}% {spike.end.percent:4}% "
                f"{spike.minutes:6.0f} {spike.per_hour:6.1f}  {spike.start.state[:24]}"
            )

    if notes:
        out.append("")
        out.append(paint("Advisories", BOLD))
        for note in notes:
            tint = COLOURS[note.severity]
            out.append(f"  {paint(SEVERITY_LABEL[note.severity], tint)} {note.title}")
            for line in _wrap(note.detail, 74):
                out.append(f"        {line}")

    return "\n".join(out)


def to_json(
    scheme: Scheme | None,
    findings: Iterable[Finding],
    notes: Iterable[Note],
    battery: BatteryReport | None = None,
) -> str:
    payload: dict = {"notes": [asdict(note) for note in notes]}
    if scheme is not None:
        payload["scheme"] = {
            "guid": scheme.guid,
            "name": scheme.name,
            "settings": len(scheme.settings),
        }
        payload["findings"] = [
            {
                "id": finding.rule.id,
                "title": finding.rule.title,
                "severity": finding.rule.severity.value,
                "phase": finding.phase,
                "current": finding.actual,
                "current_display": finding.describe_actual(),
                "recommended": finding.describe_target(),
                "fix_value": finding.fix_value,
                "subgroup": finding.rule.subgroup,
                "setting": finding.rule.setting,
                "why": finding.rule.why,
            }
            for finding in findings
        ]
    if battery is not None:
        payload["battery"] = {
            "name": battery.name,
            "manufacturer": battery.manufacturer,
            "chemistry": battery.chemistry,
            "design_capacity_mwh": battery.design_capacity,
            "full_charge_mwh": battery.full_charge_capacity,
            "lost_mwh": battery.lost_mwh,
            "cycle_count": battery.cycle_count,
            "health_percent": round(battery.health, 2),
            "wear_percent": round(battery.wear, 2),
            "monthly_loss_mwh": battery.monthly_loss(),
            "deep_discharge_days": {
                str(day): count for day, count in battery.deep_discharge_days().items()
            },
        }
    return json.dumps(payload, indent=2)
