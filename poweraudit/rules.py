"""Power-plan rules: what a healthy configuration looks like, and why.

Every GUID here is a documented Windows power setting. A rule is skipped when
its setting is absent from the scheme (hidden or unsupported on that machine).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Callable, Optional

from .powercfg import Scheme, Setting

# --- subgroups -------------------------------------------------------------

SUB_DISK = "0012ee47-9041-4b5d-9b77-535fba8b1442"
SUB_IE = "02f815b5-a5cf-4c84-bf20-649d1f75d3d8"
SUB_WIFI = "19cbb8fa-5279-450e-9fac-8a3d5fedd0c1"
SUB_SLEEP = "238c9fa8-0aad-41ed-83f4-97be242c8f20"
SUB_USB = "2a737441-1930-4402-8d77-b2bebba308a3"
SUB_IGPU = "44f3beca-a7c0-460e-9df2-bb8b99e0cba6"
SUB_PCI = "501a4d13-42af-4429-9fd1-a8218c268e20"
SUB_CPU = "54533251-82be-4824-96c1-47b60b740d00"
SUB_DISPLAY = "7516b95f-f776-4464-8c53-06167f40cc99"
SUB_MEDIA = "9596fb26-9850-41fd-ac3e-f7c3c00afd4b"
SUB_BATTERY = "e73a048d-bf27-4f12-9731-8b2076e8891f"

# --- settings --------------------------------------------------------------

DISKIDLE = "6738e2c4-e8a5-4a42-b16a-e040e769756e"
JS_TIMER = "4c793e7d-a264-42e1-87d3-7a0d2f523ccd"
WIFI_POWER = "12bbebe6-58d6-4636-95bb-3217ef867c1a"
STANDBYIDLE = "29f6c1db-86da-48c5-9fdb-f2b67b1f44da"
HYBRIDSLEEP = "94ac6d29-73ce-41a6-809f-6363ba21b47e"
HIBERNATEIDLE = "9d7815a6-7ee4-497e-8888-515a05f02364"
RTCWAKE = "bd3b718a-0680-4d9d-8ab2-e1d2b4ac806d"
USB_SUSPEND = "48e6b7a6-50f5-4782-a5d4-53bb8f07e226"
IGPU_PLAN = "3619c3f2-afb2-4afc-b0e9-e7fef372de36"
ASPM = "ee12f906-d277-404b-b6da-e5fa1a576df5"
PROCTHROTTLEMIN = "893dee8e-2bef-41e0-89c6-b55d0929964c"
PROCTHROTTLEMAX = "bc5038f7-23e0-4960-96da-33abaf5935ec"
VIDEOIDLE = "3c0bc021-c8a8-4e07-a973-6b14cbcb2b7e"
BRIGHTNESS = "aded5e82-b909-4619-9949-f5d71dac0bcb"
DIMBRIGHT = "f1fbfde2-a960-4165-9f88-50667911ce96"
ADAPTBRIGHT = "fbd9aa66-9553-4097-ba44-ed6e9d65eab8"
VIDEO_BIAS = "10778347-1370-4ee0-8bbd-33bdacaade49"
BATACTIONCRIT = "637ea02f-bbcb-4015-8e2c-a1c7b9c0b546"
BATLEVELLOW = "8183ba9a-e910-48da-8769-14ae6dc1170a"
BATLEVELCRIT = "9a66d8d7-4ff7-4ef9-b5a2-5a326ca2a469"
BATACTIONLOW = "d8742dcb-3e6a-4b3c-b3fe-374623cdcf06"
BATLEVELRESERVE = "f3c5027d-cd16-4930-aa6b-90db844a8f00"

# The dim-brightness GUID differs between Windows builds; both spellings are seen.
DIMBRIGHT_ALT = "a1662ab2-9d34-4e53-ba8b-2639badcd5b4"


class Severity(str, Enum):
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"

    @property
    def rank(self) -> int:
        return {
            "critical": 0,
            "high": 1,
            "medium": 2,
            "low": 3,
        }[self.value]


# --- value formatting ------------------------------------------------------


def pct(value: int) -> str:
    return f"{value}%"


def seconds(value: int) -> str:
    if value == 0:
        return "never"
    if value < 60:
        return f"{value}s"
    if value % 60:
        return f"{value // 60}m {value % 60}s"
    return f"{value // 60}m"


def choice(names: dict[int, str]) -> Callable[[int], str]:
    def fmt(value: int) -> str:
        return names.get(value, str(value))

    return fmt


RTCWAKE_NAMES = {0: "disabled", 1: "enabled", 2: "important only"}
ASPM_NAMES = {0: "off", 1: "moderate", 2: "maximum savings"}
IGPU_NAMES = {0: "maximum battery", 1: "balanced", 2: "maximum performance"}
WIFI_NAMES = {0: "maximum performance", 1: "low", 2: "medium", 3: "maximum savings"}
BATTERY_ACTION_NAMES = {0: "do nothing", 1: "sleep", 2: "hibernate", 3: "shut down"}
ONOFF = {0: "off", 1: "on"}
JS_NAMES = {0: "maximum savings", 1: "maximum performance"}
VIDEO_BIAS_NAMES = {0: "power saving", 1: "performance"}


# --- rules -----------------------------------------------------------------


@dataclass(frozen=True)
class Target:
    """An acceptable value plus the value to write when fixing.

    ``compare`` is one of ``eq``, ``min`` (actual >= value) or ``max``
    (actual <= value).
    """

    compare: str
    value: int
    fix: Optional[int] = None

    def ok(self, actual: int) -> bool:
        if self.compare == "eq":
            return actual == self.value
        if self.compare == "min":
            return actual >= self.value
        if self.compare == "max":
            return actual <= self.value
        raise ValueError(f"unknown comparison {self.compare!r}")

    @property
    def write_value(self) -> Optional[int]:
        """The value to write when fixing, or None if the rule is advisory."""
        if self.fix is not None:
            return self.fix
        return self.value if self.compare == "eq" else None

    def describe(self) -> str:
        sign = {"eq": "=", "min": ">=", "max": "<="}[self.compare]
        return f"{sign} {self.value}"


@dataclass(frozen=True)
class Rule:
    id: str
    title: str
    why: str
    severity: Severity
    subgroup: str
    setting: str
    format: Callable[[int], str]
    ac: Optional[Target] = None
    dc: Optional[Target] = None
    cool_exempt: bool = False
    """Skipped under ``--cool``: the cap is a deliberate thermal choice, not a fault."""


@dataclass
class Finding:
    rule: Rule
    phase: str
    actual: int
    target: Target

    @property
    def fix_value(self) -> Optional[int]:
        return self.target.write_value

    def describe_actual(self) -> str:
        return self.rule.format(self.actual)

    def describe_target(self) -> str:
        if self.target.fix is not None and self.target.compare != "eq":
            return f"{self.rule.format(self.target.fix)}"
        return self.rule.format(self.target.value)


@dataclass
class Note:
    """An observation that is not a single setting with a single value."""

    id: str
    title: str
    detail: str
    severity: Severity


RULES: tuple[Rule, ...] = (
    Rule(
        id="cpu-min-ac",
        title="Minimum processor state on AC",
        why=(
            "Holding the CPU at 100% while plugged keeps the package hot even at idle. "
            "On a thin laptop that heat soaks the battery, which is the single biggest "
            "accelerator of capacity loss. Nothing about responsiveness depends on it."
        ),
        severity=Severity.HIGH,
        subgroup=SUB_CPU,
        setting=PROCTHROTTLEMIN,
        format=pct,
        ac=Target("max", 10, fix=5),
    ),
    Rule(
        id="cpu-min-dc",
        title="Minimum processor state on battery",
        why="A low floor lets the package drop into deep C-states when idle.",
        severity=Severity.LOW,
        subgroup=SUB_CPU,
        setting=PROCTHROTTLEMIN,
        format=pct,
        dc=Target("max", 10, fix=5),
    ),
    Rule(
        id="cpu-max",
        title="Maximum processor state",
        why="Capping below 100% costs burst performance for little thermal gain.",
        severity=Severity.LOW,
        subgroup=SUB_CPU,
        setting=PROCTHROTTLEMAX,
        format=pct,
        ac=Target("eq", 100),
        dc=Target("eq", 100),
        cool_exempt=True,
    ),
    Rule(
        id="hibernate",
        title="Hibernate after",
        why=(
            "With modern standby (S0ix) a closed laptop keeps waking, draining in a bag. "
            "Hibernating after a while is the only guard against a full discharge that "
            "damages a worn cell."
        ),
        severity=Severity.HIGH,
        subgroup=SUB_SLEEP,
        setting=HIBERNATEIDLE,
        format=seconds,
        ac=Target("min", 3600, fix=10800),
        dc=Target("min", 1800, fix=7200),
    ),
    Rule(
        id="wake-timers",
        title="Allow wake timers",
        why="Timers wake the machine for updates and maintenance, often inside a bag.",
        severity=Severity.MEDIUM,
        subgroup=SUB_SLEEP,
        setting=RTCWAKE,
        format=choice(RTCWAKE_NAMES),
        ac=Target("eq", 0),
        dc=Target("eq", 0),
    ),
    Rule(
        id="sleep-after",
        title="Sleep after",
        why="An idle machine should sleep rather than sit at full power.",
        severity=Severity.LOW,
        subgroup=SUB_SLEEP,
        setting=STANDBYIDLE,
        format=seconds,
        ac=Target("max", 1800, fix=900),
        dc=Target("max", 600, fix=300),
    ),
    Rule(
        id="pcie-aspm",
        title="PCI Express link state power management",
        why=(
            "With ASPM off, the NVMe drive and the PCIe link to the iGPU never enter a "
            "low-power state. Idle draw rises by watts for no benefit."
        ),
        severity=Severity.HIGH,
        subgroup=SUB_PCI,
        setting=ASPM,
        format=choice(ASPM_NAMES),
        ac=Target("min", 1, fix=1),
        dc=Target("eq", 2),
    ),
    Rule(
        id="igpu-plan",
        title="Intel graphics power plan",
        why="Maximum performance keeps the iGPU clocked up even for a desktop.",
        severity=Severity.MEDIUM,
        subgroup=SUB_IGPU,
        setting=IGPU_PLAN,
        format=choice(IGPU_NAMES),
        ac=Target("eq", 2),
        dc=Target("max", 1, fix=1),
    ),
    Rule(
        id="wifi-dc",
        title="Wireless adapter power saving",
        why="Full-performance Wi-Fi is a steady 1-2 W of extra draw on battery.",
        severity=Severity.MEDIUM,
        subgroup=SUB_WIFI,
        setting=WIFI_POWER,
        format=choice(WIFI_NAMES),
        ac=Target("eq", 0),
        dc=Target("min", 1, fix=2),
    ),
    Rule(
        id="critical-level",
        title="Critical battery level",
        why=(
            "Li-ion cells below roughly 3.0 V per cell lose lithium permanently. A 2% "
            "floor pushes the pack right into that region on every deep discharge."
        ),
        severity=Severity.CRITICAL,
        subgroup=SUB_BATTERY,
        setting=BATLEVELCRIT,
        format=pct,
        ac=Target("min", 5, fix=5),
        dc=Target("min", 5, fix=5),
    ),
    Rule(
        id="low-level",
        title="Low battery level",
        why="The warning must arrive early enough to reach a charger.",
        severity=Severity.HIGH,
        subgroup=SUB_BATTERY,
        setting=BATLEVELLOW,
        format=pct,
        ac=Target("min", 10, fix=15),
        dc=Target("min", 10, fix=15),
    ),
    Rule(
        id="reserve-level",
        title="Reserve battery level",
        why="The reserve keeps a little headroom so the pack never sits at absolute zero.",
        severity=Severity.MEDIUM,
        subgroup=SUB_BATTERY,
        setting=BATLEVELRESERVE,
        format=pct,
        ac=Target("min", 5, fix=7),
        dc=Target("min", 5, fix=7),
    ),
    Rule(
        id="critical-action",
        title="Critical battery action",
        why="Hibernating preserves state and stops the pack from being pulled flat.",
        severity=Severity.MEDIUM,
        subgroup=SUB_BATTERY,
        setting=BATACTIONCRIT,
        format=choice(BATTERY_ACTION_NAMES),
        ac=Target("eq", 2),
        dc=Target("eq", 2),
    ),
    Rule(
        id="low-action",
        title="Low battery action",
        why="Doing nothing at the low mark is fine; the critical action is the backstop.",
        severity=Severity.LOW,
        subgroup=SUB_BATTERY,
        setting=BATACTIONLOW,
        format=choice(BATTERY_ACTION_NAMES),
        dc=Target("max", 2),
    ),
    Rule(
        id="display-off",
        title="Turn off display after",
        why="The panel is often the largest idle consumer on a laptop.",
        severity=Severity.LOW,
        subgroup=SUB_DISPLAY,
        setting=VIDEOIDLE,
        format=seconds,
        ac=Target("max", 900, fix=600),
        dc=Target("max", 300, fix=240),
    ),
    Rule(
        id="disk-idle",
        title="Turn off hard disk after",
        why="On an SSD this setting does nothing useful and only parks the controller.",
        severity=Severity.LOW,
        subgroup=SUB_DISK,
        setting=DISKIDLE,
        format=seconds,
        ac=Target("eq", 0),
        dc=Target("eq", 0),
    ),
    Rule(
        id="usb-suspend",
        title="USB selective suspend",
        why="Idle USB devices should be allowed to suspend.",
        severity=Severity.LOW,
        subgroup=SUB_USB,
        setting=USB_SUSPEND,
        format=choice(ONOFF),
        ac=Target("eq", 1),
        dc=Target("eq", 1),
    ),
    Rule(
        id="video-bias-dc",
        title="Video playback quality bias",
        why="Hardware decode with the power-saving bias saves several watts on battery.",
        severity=Severity.LOW,
        subgroup=SUB_MEDIA,
        setting=VIDEO_BIAS,
        format=choice(VIDEO_BIAS_NAMES),
        dc=Target("eq", 0),
    ),
    Rule(
        id="js-timer-dc",
        title="JavaScript timer frequency",
        why="Full timer resolution in the browser wakes the CPU constantly on battery.",
        severity=Severity.LOW,
        subgroup=SUB_IE,
        setting=JS_TIMER,
        format=choice(JS_NAMES),
        dc=Target("eq", 0),
    ),
)


def find_setting(scheme: Scheme, subgroup: str, setting: str) -> Optional[Setting]:
    for candidate in scheme.settings:
        if candidate.subgroup_guid.lower() != subgroup.lower():
            continue
        if candidate.guid.lower() == setting.lower():
            return candidate
    return None


def evaluate(scheme: Scheme, cool: bool = False) -> list[Finding]:
    findings: list[Finding] = []
    for rule in RULES:
        if cool and rule.cool_exempt:
            continue
        setting = find_setting(scheme, rule.subgroup, rule.setting)
        if setting is None:
            continue
        for phase, target, actual in (
            ("AC", rule.ac, setting.ac),
            ("DC", rule.dc, setting.dc),
        ):
            if target is None or actual is None:
                continue
            if not target.ok(actual):
                findings.append(Finding(rule, phase, actual, target))
    findings.sort(key=lambda f: (f.rule.severity.rank, f.rule.title, f.phase))
    return findings


def cross_checks(scheme: Scheme) -> list[Note]:
    """Observations that need more than one setting to judge."""
    notes: list[Note] = []

    dim = find_setting(scheme, SUB_DISPLAY, DIMBRIGHT) or find_setting(
        scheme, SUB_DISPLAY, DIMBRIGHT_ALT
    )
    normal = find_setting(scheme, SUB_DISPLAY, BRIGHTNESS)
    if dim and normal and dim.ac is not None and normal.ac is not None:
        if dim.ac >= normal.ac:
            notes.append(
                Note(
                    id="dim-above-normal",
                    title="Dimmed brightness is not below normal brightness",
                    detail=(
                        f"Normal brightness is {normal.ac}% but the dimmed value is "
                        f"{dim.ac}%. Dimming therefore brightens the screen. Set the "
                        f"dimmed value below the normal one, for example "
                        f"{max(0, normal.ac - 16)}%."
                    ),
                    severity=Severity.MEDIUM,
                )
            )

    hybrid = find_setting(scheme, SUB_SLEEP, HYBRIDSLEEP)
    if hybrid is not None and hybrid.ac == 1:
        notes.append(
            Note(
                id="hybrid-sleep",
                title="Hybrid sleep is enabled",
                detail=(
                    "Hybrid sleep only matters on machines that support S3. On modern "
                    "standby systems the setting is ignored; hibernate-after is the one "
                    "that actually protects the battery."
                ),
                severity=Severity.LOW,
            )
        )

    adaptive = find_setting(scheme, SUB_DISPLAY, ADAPTBRIGHT)
    if adaptive is not None and adaptive.dc == 0:
        notes.append(
            Note(
                id="adaptive-brightness",
                title="Adaptive brightness is off on battery",
                detail=(
                    "Optional. Enabling it on DC lets the panel dim in low light, which "
                    "is worth a few percent of runtime. Skip it if you dislike the "
                    "brightness drifting."
                ),
                severity=Severity.LOW,
            )
        )

    return notes


def cool_notes(scheme: Scheme) -> list[Note]:
    """Report the deliberate cap that ``--cool`` stops auditing."""
    cap = find_setting(scheme, SUB_CPU, PROCTHROTTLEMAX)
    floor = find_setting(scheme, SUB_CPU, PROCTHROTTLEMIN)
    if cap is None:
        return []
    parts = []
    if cap.ac is not None:
        parts.append(f"AC {cap.ac}%")
    if cap.dc is not None:
        parts.append(f"DC {cap.dc}%")
    detail = (
        f"Maximum processor state is {', '.join(parts)}. The cap is treated as a "
        "deliberate thermal choice and is not reported as a fault."
    )
    if floor is not None and floor.ac is not None:
        detail += f" Minimum state is {floor.ac}% AC."
    return [
        Note(
            id="cool-cap",
            title="Cool profile: processor cap accepted",
            detail=detail,
            severity=Severity.LOW,
        )
    ]


def fixes(scheme: Scheme, cool: bool = False) -> list[tuple[str, str, int, bool]]:
    """Return ``(subgroup, setting, value, is_ac)`` for every writable fix."""
    actions: list[tuple[str, str, int, bool]] = []
    for finding in evaluate(scheme, cool=cool):
        value = finding.fix_value
        if value is None:
            continue
        actions.append(
            (
                finding.rule.subgroup,
                finding.rule.setting,
                value,
                finding.phase == "AC",
            )
        )
    return actions


# --- battery advisories ----------------------------------------------------


def battery_advisories(report, deep_threshold: int = 5) -> list[Note]:
    """Health-based notes derived from a battery report."""
    notes: list[Note] = []

    if report.design_capacity and report.health < 80:
        notes.append(
            Note(
                id="health-low",
                title=f"Battery health is {report.health:.1f}%",
                detail=(
                    f"Full charge is {report.full_charge_capacity:,} mWh against a "
                    f"{report.design_capacity:,} mWh design capacity: {report.lost_mwh:,} "
                    f"mWh lost, {report.cycle_count} cycles logged. Capacity this low is "
                    "usually heat and deep discharge rather than cycle count alone."
                ),
                severity=Severity.HIGH,
            )
        )

    days = report.deep_discharge_days(deep_threshold)
    if days:
        total = sum(days.values())
        worst = sorted(days.items(), key=lambda kv: kv[1], reverse=True)[:3]
        listed = ", ".join(f"{day} x{count}" for day, count in worst)
        notes.append(
            Note(
                id="deep-discharge",
                title=f"{total} deep discharges below {deep_threshold}% in the report window",
                detail=(
                    f"Across {len(days)} separate days. Worst days: {listed}. "
                    "Each one lands the cells below their safe floor and costs capacity "
                    "permanently. Charge at 20-30% instead of waiting for the warning."
                ),
                severity=Severity.CRITICAL,
            )
        )

    spikes = report.drain_spikes()
    if spikes:
        worst = spikes[0]
        if worst.per_hour >= 10 and worst.minutes >= 10:
            standby = "standby" in worst.end.state.lower()
            hint = (
                "The drop continues across a standby transition, which points at either "
                "something waking the machine or a pack that sags under load. "
                "Hibernate-after separates the two: if the drop continues while "
                "hibernated, it is the cell."
                if standby
                else "That is a heavy sustained load. If it was not a game or a build, "
                "something is running that should not be."
            )
            notes.append(
                Note(
                    id="drain-spike",
                    title=f"Fast discharge on battery: {worst.per_hour:.0f}%/h",
                    detail=(
                        f"{worst.start.when} {worst.start.percent}% -> "
                        f"{worst.end.when} {worst.end.percent}% in {worst.minutes:.0f} min "
                        f"({worst.start.state} -> {worst.end.state}). {hint}"
                    ),
                    severity=Severity.HIGH,
                )
            )

    loss = report.monthly_loss()
    if loss and loss > 200:
        notes.append(
            Note(
                id="capacity-trend",
                title=f"Losing about {loss:.0f} mWh of full charge per month",
                detail=(
                    "Measured across the capacity history table. At this rate the pack "
                    "drops another 10 points of health within a year. Heat and time spent "
                    "at high state of charge are the levers."
                ),
                severity=Severity.MEDIUM,
            )
        )

    return notes
