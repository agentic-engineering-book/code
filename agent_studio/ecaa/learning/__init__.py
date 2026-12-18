"""Learning without weight updates, under a fixed authority.

Experience changes what the proposing model is told (lessons), which read-only
procedures run before it decides (skills) and how much optional checking is
bought (calibration). It never changes the policy, the verifier or the commit
controller. Only trusted code writes here, from verifier reports.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ecaa.learning.calibration import MANDATORY, OPTIONAL, Calibration, brier, task_group
from ecaa.learning.lessons import failure_codes, lesson_text
from ecaa.learning.memory import ExperienceStore, FrozenMemoryError
from ecaa.learning.skills import (
    GATHER_OFFICIAL_RECORDS,
    Skill,
    SkillRegistry,
    SkillStep,
    default_registry,
    run_skill,
)


@dataclass
class Learning:
    """What an E2 to E4 agent carries from task to task."""

    memory: ExperienceStore = field(default_factory=ExperienceStore)
    skills: SkillRegistry | None = None
    calibration: Calibration = field(default_factory=Calibration)
    memory_enabled: bool = True   # off: no lessons are read and none are written
    learn: bool = True            # this holder may write (freeze() stops every holder)

    def view(self, memory_enabled: bool | None = None, learn: bool | None = None) -> Learning:
        """The same stores with different per-run switches (for concurrent runs)."""
        return Learning(memory=self.memory, skills=self.skills, calibration=self.calibration,
                        memory_enabled=self.memory_enabled if memory_enabled is None
                        else memory_enabled,
                        learn=self.learn if learn is None else learn)

    @property
    def frozen(self) -> bool:
        return self.memory.frozen

    def freeze(self) -> None:
        """Held-out evaluation: reads only, no learning writes anywhere."""
        self.memory.freeze()
        self.calibration.freeze()
        if self.skills is not None:
            self.skills.freeze()

    def unfreeze(self) -> None:
        self.memory.unfreeze()
        self.calibration.unfreeze()
        if self.skills is not None:
            self.skills.unfreeze()

    def snapshot(self) -> dict[str, Any]:
        return {"frozen": self.frozen, "memory_enabled": self.memory_enabled,
                "learn": self.learn,
                "clock": self.memory.clock, "lessons": self.memory.lessons(),
                "skills": self.skills.listing() if self.skills else [],
                "skill_log": list(self.skills.log) if self.skills else [],
                "calibration": self.calibration.table()}


def new_learning(domain: str = "procurement", path: str | Path = ":memory:",
                 skills: bool = True, min_support: int = 2, ttl: int | None = None,
                 threshold: float = 0.85, min_observations: int = 5) -> Learning:
    """An empty memory, the default skill registry and a fresh calibration."""
    from ecaa.domains import get_domain
    registry = default_registry(get_domain(domain)) if skills else None
    return Learning(memory=ExperienceStore(path, min_support=min_support, ttl=ttl),
                    skills=registry,
                    calibration=Calibration(threshold=threshold,
                                            min_observations=min_observations))


__all__ = [
    "GATHER_OFFICIAL_RECORDS", "MANDATORY", "OPTIONAL", "Calibration", "ExperienceStore",
    "FrozenMemoryError", "Learning", "Skill", "SkillRegistry", "SkillStep", "brier",
    "default_registry", "failure_codes", "lesson_text", "new_learning", "run_skill",
    "task_group",
]
