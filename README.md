# poweraudit

[![tests](https://github.com/hxxrith/poweraudit/actions/workflows/ci.yml/badge.svg)](https://github.com/hxxrith/poweraudit/actions/workflows/ci.yml)

Audit and repair Windows power plans, and read battery health out of the report
Windows already generates.

`powercfg` tells you what every setting is currently set to. It does not tell you
whether those values are sane, what they cost, or how to undo a change.
`poweraudit` does.

## What it does

- Reads every setting in a power scheme and grades it against a rule set written
  for laptops, not desktops.
- Explains the consequence of each bad value instead of just printing a diff.
- Parses `powercfg /batteryreport` for design capacity, real capacity, wear, cycle
  count, capacity trend per month, deep discharge days, and fast-drain events.
- Backs up the scheme to JSON before touching anything, and restores it in one
  command.

Stdlib only. No dependencies, no telemetry, nothing to install beyond Python 3.9+.

## Install

From a clone:

```console
git clone https://github.com/hxxrith/poweraudit.git
cd poweraudit
pip install .
```

Straight from git, no clone:

```console
pip install git+https://github.com/hxxrith/poweraudit.git
```

Or run it from the source tree with nothing installed:

```console
python -m poweraudit audit
```

Not on PyPI yet, so `pip install poweraudit` will not find it.

There is no `requirements.txt` because there are no runtime dependencies. The only
thing outside the standard library is `pytest`, and it lives in the `dev` extra:

```console
pip install ".[dev]"
```

## Commands

### audit

```console
poweraudit audit
poweraudit audit --json
poweraudit audit --battery C:\path\to\battery-report.html
```

Exit code is `1` when a rule fails, `0` when the scheme is clean. That makes it
usable as a scheduled task or a pre-deploy check.

```
Power scheme  High performance  8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c
Settings read: 28    Findings: 3    Notes: 2

SEV    SETTING                        NOW                SHOULD
-------------------------------------------------------------------
CRIT   Critical battery level    DC    2%                 5%
HIGH   Hibernate after           DC    never              2h
HIGH   PCI Express link state    DC    off                maximum savings
```

#### `--cool`: a deliberate performance cap is not a fault

By default a maximum processor state below 100% is reported as a low finding,
because the rule assumes you want full burst performance. If you capped it on
purpose — a 15 W laptop whose fan never stops, a machine used on your lap — say
so and the finding disappears:

```console
poweraudit audit --cool
poweraudit fix --cool --dry-run
```

Under `--cool` the cap is reported as a note instead, so you still see the value
in force. Every other rule keeps firing. `fix --cool` also leaves the cap alone
rather than raising it back to 100%.

### battery

```console
poweraudit battery
poweraudit battery --report battery-report.html --json
```

Generates a fresh report if none is given. `powercfg /batteryreport` does **not**
need administrator rights, so this works from a normal prompt.

```
  design capacity       42,067 mWh
  full charge now       32,101 mWh
  lost                   9,966 mWh
  cycle count              529
  health              76.3%  #####################.......
  trend                317 mWh lost per month
```

### fix

```console
poweraudit fix --dry-run              # show the changes, write nothing
poweraudit fix                        # prompt, then apply
poweraudit fix --yes                  # no prompt
poweraudit fix --new-scheme "Tuned"   # clone first, edit the clone
```

Every run writes `~/.poweraudit/backups/powerplan-<timestamp>.json` before it
touches a value, and prints the exact command to roll back.

`--new-scheme` uses `powercfg /duplicatescheme`, so the original scheme is never
modified. That is the safest way to try a configuration out: you can switch back
by activating the old scheme, no restore needed.

### restore

```console
poweraudit restore ~/.poweraudit/backups/powerplan-20261130-101500.json
poweraudit backups
```

## The rule set

Each rule carries a severity, the reason it exists, and the value it wants.

| Rule | Why it is there |
| --- | --- |
| Minimum processor state on AC below 10% | A 100% floor keeps the package hot at idle, which cooks the battery sitting next to it |
| Hibernate after | Modern standby drains a closed laptop; hibernating is the only backstop |
| PCIe ASPM on | With ASPM off the NVMe and iGPU link never idle down |
| Intel graphics plan on DC | Balanced instead of maximum performance on battery |
| Wi-Fi power saving on DC | Full-performance Wi-Fi is a steady extra watt |
| Critical battery level >= 5% | Below roughly 3.0 V per cell, capacity loss is permanent |
| Low battery level >= 10% | The warning has to arrive early enough to reach a charger |
| Reserve battery level >= 5% | Keeps headroom so the pack never sits at zero |
| Critical battery action = hibernate | Preserves state and stops the pack being pulled flat |
| Wake timers disabled | Timers wake the machine for maintenance, often in a bag |
| Disk idle = never | Pointless on an SSD and only parks the controller |
| Dimmed brightness below normal brightness | If dimmed is higher, "dimming" brightens the screen |

Rules whose settings are absent from the scheme are skipped, so this works on
machines where a setting is hidden or unsupported.

Add a rule by appending a `Rule(...)` to `RULES` in `poweraudit/rules.py`. Nothing
else needs changing: audit, fix, JSON output and the backup cover it automatically.

## Safety model

- Read-only commands (`audit`, `battery`, `backups`) never write.
- `fix` captures every value in the scheme first and refuses to proceed silently.
- `--dry-run` prints the plan and exits.
- `--new-scheme` leaves the original scheme byte-identical.
- `restore` writes only the values present in the backup file.

`powercfg` changes are per-user and do not need a reboot to take effect.

## Tests

```console
pip install ".[dev]"
python -m pytest
```

The suite runs against saved fixtures, so it works on any OS and in CI without a
Windows machine.

## License

MIT
