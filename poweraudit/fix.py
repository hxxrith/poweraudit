"""Backup, apply and restore power-plan changes."""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Optional

from . import powercfg
from .powercfg import Scheme

_ACTIVE_RE = re.compile(r"([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})")


@dataclass
class SavedValue:
    subgroup: str
    setting: str
    name: str
    ac: Optional[int]
    dc: Optional[int]


@dataclass
class Backup:
    created: str
    scheme_guid: str
    scheme_name: str
    values: list[SavedValue]

    def save(self, path: Path) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "created": self.created,
            "scheme_guid": self.scheme_guid,
            "scheme_name": self.scheme_name,
            "values": [asdict(value) for value in self.values],
        }
        path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        return path

    @classmethod
    def load(cls, path: Path) -> "Backup":
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
        return cls(
            created=payload.get("created", ""),
            scheme_guid=payload["scheme_guid"],
            scheme_name=payload.get("scheme_name", ""),
            values=[SavedValue(**value) for value in payload["values"]],
        )


def capture(scheme: Scheme) -> Backup:
    return Backup(
        created=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        scheme_guid=scheme.guid,
        scheme_name=scheme.name,
        values=[
            SavedValue(
                subgroup=setting.subgroup_guid,
                setting=setting.guid,
                name=setting.name or setting.alias,
                ac=setting.ac,
                dc=setting.dc,
            )
            for setting in scheme.settings
        ],
    )


def default_backup_path(label: str = "") -> Path:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    suffix = f"-{label}" if label else ""
    root = Path.home() / ".poweraudit" / "backups"
    return root / f"powerplan-{stamp}{suffix}.json"


@dataclass
class Applied:
    subgroup: str
    setting: str
    value: int
    phase: str
    ok: bool
    error: str = ""


def apply(
    scheme_guid: str,
    actions: Iterable[tuple[str, str, int, bool]],
    *,
    dry_run: bool = False,
) -> list[Applied]:
    results: list[Applied] = []
    for subgroup, setting, value, is_ac in actions:
        phase = "AC" if is_ac else "DC"
        if dry_run:
            results.append(Applied(subgroup, setting, value, phase, True))
            continue
        try:
            powercfg.set_value(scheme_guid, subgroup, setting, value, ac=is_ac)
            results.append(Applied(subgroup, setting, value, phase, True))
        except powercfg.PowerCfgError as exc:
            results.append(Applied(subgroup, setting, value, phase, False, str(exc)))
    if not dry_run and any(result.ok for result in results):
        powercfg.activate(scheme_guid)
    return results


def restore(backup: Backup, *, dry_run: bool = False) -> list[Applied]:
    actions = []
    for value in backup.values:
        if value.ac is not None:
            actions.append((value.subgroup, value.setting, value.ac, True))
        if value.dc is not None:
            actions.append((value.subgroup, value.setting, value.dc, False))
    return apply(backup.scheme_guid, actions, dry_run=dry_run)


def duplicate(scheme_guid: str) -> Optional[str]:
    """Clone a scheme and return the new GUID."""
    output = powercfg.check("/duplicatescheme", scheme_guid)
    match = _ACTIVE_RE.search(output)
    return match.group(1) if match else None


def rename(scheme_guid: str, name: str) -> None:
    powercfg.check("/changename", scheme_guid, name)


def delete(scheme_guid: str) -> None:
    powercfg.check("/delete", scheme_guid)
