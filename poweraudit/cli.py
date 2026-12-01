"""Command line entry point."""

from __future__ import annotations

import argparse
import sys
import tempfile
from pathlib import Path
from typing import Optional, Sequence

from . import __version__, battery, fix, powercfg, report, rules
from .powercfg import PowerCfgError, Scheme


def _scheme(guid: Optional[str]) -> Scheme:
    schemes = powercfg.query()
    if guid:
        needle = guid.lower()
        for scheme in schemes:
            if scheme.guid.lower() == needle or scheme.name.lower() == needle:
                return scheme
        raise SystemExit(f"no scheme matches {guid!r}")
    for scheme in schemes:
        if scheme.active:
            return scheme
    if schemes:
        return schemes[0]
    raise SystemExit("powercfg reported no power schemes")


def _battery(path: Optional[str], enabled: bool):
    if not enabled:
        return None
    if path:
        return battery.load(path)
    with tempfile.TemporaryDirectory() as folder:
        generated = Path(folder) / "battery-report.html"
        powercfg.battery_report(generated)
        return battery.load(generated)


def cmd_audit(args: argparse.Namespace) -> int:
    scheme = _scheme(args.scheme)
    findings = rules.evaluate(scheme, cool=args.cool)
    notes = list(rules.cross_checks(scheme))
    if args.cool:
        notes.extend(rules.cool_notes(scheme))

    pack = _battery(args.battery, not args.no_battery)
    if pack is not None:
        notes.extend(rules.battery_advisories(pack))

    if args.json:
        print(
            report.to_json(
                scheme,
                findings,
                notes,
                battery=pack if args.no_battery is False else None,
            )
        )
    else:
        print(report.render_audit(scheme, findings, notes, colour=report.use_colour()))
        if pack is not None:
            print()
            print(report.render_battery(pack, [], colour=report.use_colour()))

    return 1 if findings else 0


def cmd_battery(args: argparse.Namespace) -> int:
    if args.report:
        pack = battery.load(args.report)
        source = args.report
    else:
        target = Path(tempfile.gettempdir()) / "poweraudit-battery.html"
        powercfg.battery_report(target)
        pack = battery.load(target)
        source = str(target)

    notes = rules.battery_advisories(pack)
    if args.json:
        print(report.to_json(None, [], notes, battery=pack))
    else:
        print(report.render_battery(pack, notes, colour=report.use_colour()))
        print()
        print(f"Report: {source}")
    return 0


def cmd_fix(args: argparse.Namespace) -> int:
    scheme = _scheme(args.scheme)
    findings = rules.evaluate(scheme, cool=args.cool)
    actions = rules.fixes(scheme, cool=args.cool)

    if not actions:
        print("Nothing to change: every checked setting already passes.")
        return 0

    target_guid = scheme.guid
    cloned = False
    if args.new_scheme and not args.dry_run:
        new_guid = fix.duplicate(scheme.guid)
        if not new_guid:
            raise SystemExit("powercfg /duplicatescheme returned no GUID")
        fix.rename(new_guid, args.new_scheme)
        target_guid = new_guid
        cloned = True

    label = "clone" if cloned else "active"
    backup_path = fix.default_backup_path(label)
    backup = fix.capture(scheme)
    if not args.dry_run:
        backup.save(backup_path)

    print(f"Scheme : {scheme.name} ({target_guid})")
    if cloned:
        print(f"Clone  : {args.new_scheme} (original scheme left untouched)")
    print(f"Changes: {len(actions)}")
    if not args.dry_run:
        print(f"Backup : {backup_path}")
    print()

    for finding in findings:
        if finding.fix_value is None:
            continue
        print(
            f"  {finding.phase}  {finding.rule.title:<44} "
            f"{finding.describe_actual():>14} -> {finding.describe_target()}"
        )

    if args.dry_run:
        print("\nDry run: nothing written.")
        return 0

    if not args.yes:
        answer = input("\nApply these changes? [y/N] ").strip().lower()
        if answer not in {"y", "yes"}:
            print("Aborted. No changes made.")
            return 0

    results = fix.apply(target_guid, actions)
    failed = [result for result in results if not result.ok]
    print(f"\nApplied {len(results) - len(failed)}/{len(results)} settings.")
    for result in failed:
        print(f"  FAILED {result.phase} {result.setting}: {result.error}")

    print(f"\nRoll back with:\n  poweraudit restore \"{backup_path}\"")
    return 1 if failed else 0


def cmd_restore(args: argparse.Namespace) -> int:
    path = Path(args.backup)
    if not path.exists():
        raise SystemExit(f"backup not found: {path}")
    backup = fix.load(path)
    print(f"Backup : {path}")
    print(f"Created: {backup.created}")
    print(f"Scheme : {backup.scheme_name} ({backup.scheme_guid})")
    print(f"Values : {len(backup.values)}")

    if args.dry_run:
        print("\nDry run: nothing written.")
        return 0

    if not args.yes:
        answer = input("\nRestore these values? [y/N] ").strip().lower()
        if answer not in {"y", "yes"}:
            print("Aborted.")
            return 0

    results = fix.restore(backup)
    failed = [result for result in results if not result.ok]
    print(f"Restored {len(results) - len(failed)}/{len(results)} settings.")
    for result in failed:
        print(f"  FAILED {result.phase} {result.setting}: {result.error}")
    return 1 if failed else 0


def cmd_backups(args: argparse.Namespace) -> int:
    folder = fix.default_backup_path().parent
    if not folder.exists():
        print(f"No backups in {folder}")
        return 0
    files = sorted(folder.glob("*.json"))
    for path in files:
        backup = fix.Backup.load(path)
        print(f"{backup.created}  {backup.scheme_name:<24} {path.name}")
    if not files:
        print(f"No backups in {folder}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="poweraudit",
        description="Audit and repair Windows power plans and battery health.",
    )
    parser.add_argument("--version", action="version", version=f"poweraudit {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    audit = sub.add_parser("audit", help="check the active scheme against the rules")
    audit.add_argument("--scheme", help="scheme GUID or name (default: active)")
    audit.add_argument("--battery", help="path to an existing battery report HTML")
    audit.add_argument("--no-battery", action="store_true", help="skip battery analysis")
    audit.add_argument("--json", action="store_true", help="machine readable output")
    audit.add_argument(
        "--cool",
        action="store_true",
        help="accept a deliberate maximum-processor-state cap instead of flagging it",
    )
    audit.set_defaults(func=cmd_audit)

    batt = sub.add_parser("battery", help="analyse battery health and discharge history")
    batt.add_argument("--report", help="use an existing battery report HTML")
    batt.add_argument("--json", action="store_true")
    batt.set_defaults(func=cmd_battery)

    repair = sub.add_parser("fix", help="apply the recommended values")
    repair.add_argument("--scheme", help="scheme GUID or name (default: active)")
    repair.add_argument("--dry-run", action="store_true", help="show changes only")
    repair.add_argument("--yes", action="store_true", help="skip the confirmation prompt")
    repair.add_argument(
        "--cool",
        action="store_true",
        help="keep a capped maximum processor state instead of raising it to 100%%",
    )
    repair.add_argument(
        "--new-scheme",
        metavar="NAME",
        help="clone the scheme under this name and edit the clone",
    )
    repair.set_defaults(func=cmd_fix)

    restore = sub.add_parser("restore", help="restore values from a backup file")
    restore.add_argument("backup", help="path to a backup JSON file")
    restore.add_argument("--dry-run", action="store_true")
    restore.add_argument("--yes", action="store_true")
    restore.set_defaults(func=cmd_restore)

    backups = sub.add_parser("backups", help="list saved backups")
    backups.set_defaults(func=cmd_backups)

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except PowerCfgError as exc:
        print(f"powercfg error: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("interrupted", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
