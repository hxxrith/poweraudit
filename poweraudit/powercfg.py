"""Thin wrapper around Windows ``powercfg`` plus a parser for its text output."""

from __future__ import annotations

import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

_SCHEME_RE = re.compile(r"^Power Scheme GUID:\s*([0-9a-fA-F-]{36})\s*(?:\((.*)\))?")
_SUBGROUP_RE = re.compile(r"^\s*Subgroup GUID:\s*([0-9a-fA-F-]{36})\s*(?:\((.*)\))?")
_SETTING_RE = re.compile(r"^\s*Power Setting GUID:\s*([0-9a-fA-F-]{36})\s*(?:\((.*)\))?")
_ALIAS_RE = re.compile(r"^\s*GUID Alias:\s*(\S+)")
_MIN_RE = re.compile(r"^\s*Minimum Possible Setting:\s*(0x[0-9a-fA-F]+|\d+)")
_MAX_RE = re.compile(r"^\s*Maximum Possible Setting:\s*(0x[0-9a-fA-F]+|\d+)")
_UNIT_RE = re.compile(r"^\s*Possible Settings units:\s*(.+?)\s*$")
_AC_RE = re.compile(r"^\s*Current AC Power Setting Index:\s*(0x[0-9a-fA-F]+|\d+)")
_DC_RE = re.compile(r"^\s*Current DC Power Setting Index:\s*(0x[0-9a-fA-F]+|\d+)")
_INC_RE = re.compile(r"^\s*Possible Settings increment:\s*(0x[0-9a-fA-F]+|\d+)")


class PowerCfgError(RuntimeError):
    pass


def _num(text: str) -> Optional[int]:
    try:
        return int(text, 16) if text.lower().startswith("0x") else int(text)
    except (TypeError, ValueError):
        return None


@dataclass
class Setting:
    """A single power setting inside a scheme."""

    subgroup_guid: str
    subgroup: str
    guid: str
    name: str
    alias: str = ""
    ac: Optional[int] = None
    dc: Optional[int] = None
    minimum: Optional[int] = None
    maximum: Optional[int] = None
    increment: Optional[int] = None
    units: str = ""


@dataclass
class Scheme:
    """A power scheme (plan) and every setting it defines."""

    guid: str
    name: str
    active: bool = False
    settings: list[Setting] = field(default_factory=list)
    subgroup_aliases: dict[str, str] = field(default_factory=dict)

    def find(self, guid_or_alias: str) -> Optional[Setting]:
        needle = guid_or_alias.lower()
        for setting in self.settings:
            if setting.guid.lower() == needle or setting.alias.lower() == needle:
                return setting
        return None

    def by_subgroup(self, guid: str) -> list[Setting]:
        return [s for s in self.settings if s.subgroup_guid.lower() == guid.lower()]


def run(*args: str) -> subprocess.CompletedProcess:
    if sys.platform != "win32":
        raise PowerCfgError("powercfg is only available on Windows")
    return subprocess.run(
        ["powercfg", *args],
        capture_output=True,
        text=True,
        errors="replace",
        check=False,
    )


def check(*args: str) -> str:
    """Run powercfg, raising on non-zero exit."""
    proc = run(*args)
    if proc.returncode != 0:
        message = (proc.stderr or proc.stdout or "").strip()
        raise PowerCfgError(f"powercfg {' '.join(args)} failed: {message}")
    return proc.stdout


def parse_dump(text: str) -> list[Scheme]:
    """Parse the output of ``powercfg /q`` into schemes.

    The parser is a small state machine: whichever entity was seen last owns the
    following alias and index lines.
    """
    schemes: list[Scheme] = []
    scheme: Optional[Scheme] = None
    subgroup: Optional[Setting] = None
    setting: Optional[Setting] = None

    for raw in text.splitlines():
        if not raw.strip():
            continue

        match = _SCHEME_RE.match(raw)
        if match:
            scheme = Scheme(guid=match.group(1), name=(match.group(2) or "").strip())
            schemes.append(scheme)
            subgroup = None
            setting = None
            continue

        match = _SUBGROUP_RE.match(raw)
        if match and scheme is not None:
            subgroup_guid = match.group(1)
            subgroup_alias = (match.group(2) or "").strip()
            scheme.subgroup_aliases[subgroup_guid.lower()] = subgroup_alias
            subgroup = Setting(
                subgroup_guid=subgroup_guid,
                subgroup=subgroup_alias,
                guid=subgroup_guid,
                name=subgroup_alias,
            )
            setting = None
            continue

        match = _SETTING_RE.match(raw)
        if match and scheme is not None:
            subgroup_guid = subgroup.subgroup_guid if subgroup else ""
            subgroup_alias = subgroup.subgroup if subgroup else ""
            setting = Setting(
                subgroup_guid=subgroup_guid,
                subgroup=subgroup_alias,
                guid=match.group(1),
                name=(match.group(2) or "").strip(),
            )
            scheme.settings.append(setting)
            continue

        match = _ALIAS_RE.match(raw)
        if match:
            alias = match.group(1).strip()
            if setting is not None and not setting.alias:
                setting.alias = alias
            elif subgroup is not None:
                subgroup.alias = alias
                if subgroup.guid.lower() in (scheme.subgroup_aliases if scheme else {}):
                    scheme.subgroup_aliases[subgroup.guid.lower()] = alias
            elif scheme is not None:
                scheme.name = scheme.name or alias
            continue

        if setting is None:
            continue

        for pattern, attr in (
            (_MIN_RE, "minimum"),
            (_MAX_RE, "maximum"),
            (_INC_RE, "increment"),
            (_AC_RE, "ac"),
            (_DC_RE, "dc"),
        ):
            match = pattern.match(raw)
            if match:
                setattr(setting, attr, _num(match.group(1)))
                break
        else:
            match = _UNIT_RE.match(raw)
            if match:
                setting.units = match.group(1)

    return schemes


def query() -> list[Scheme]:
    """Return every scheme on the machine, with the active one flagged."""
    schemes = parse_dump(check("/q"))
    active = active_scheme()
    if active:
        for scheme in schemes:
            if scheme.guid.lower() == active.guid.lower():
                scheme.active = True
    return schemes


def active_scheme() -> Optional[Scheme]:
    proc = run("/getactivescheme")
    if proc.returncode != 0:
        return None
    match = _SCHEME_RE.match(proc.stdout.strip().splitlines()[0] if proc.stdout.strip() else "")
    if not match:
        return None
    return Scheme(guid=match.group(1), name=(match.group(2) or "").strip(), active=True)


def set_value(scheme_guid: str, subgroup: str, setting: str, value: int, *, ac: bool) -> None:
    flag = "/setacvalueindex" if ac else "/setdcvalueindex"
    check(flag, scheme_guid, subgroup, setting, str(value))


def activate(scheme_guid: str) -> None:
    check("/setactive", scheme_guid)


def battery_report(path: str | Path) -> Path:
    """Write a battery report HTML file and return its path."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    check("/batteryreport", "/output", str(target))
    return target


def schemes() -> list[Scheme]:
    """Every scheme on the machine, active one flagged."""
    return query()

