from dataclasses import dataclass, field
from enum import Enum
from typing import Mapping, Optional


@dataclass(frozen=True)
class JobProgress:
    operation: str
    phase: str
    completed: int
    total: int
    unit: str = "files"
    latest: Optional[str] = None

    def __post_init__(self):
        if not self.operation or not self.phase or not self.unit:
            raise ValueError("Progress operation, phase, and unit are required.")
        if self.total <= 0 or not 0 <= self.completed <= self.total:
            raise ValueError("Progress counts must satisfy 0 <= completed <= total.")


class JobOutcome(str, Enum):
    COMPLETED = "completed"
    CANCELLED = "cancelled"
    PARTIAL = "partial"
    FAILED = "failed"


@dataclass(frozen=True)
class JobResult:
    operation: str
    outcome: JobOutcome
    processed: int = 0
    succeeded: int = 0
    total: int = 0
    error_count: int = 0
    preview: bool = False
    copy_mode: bool = False
    counts: Mapping[str, int] = field(default_factory=dict)

    def __post_init__(self):
        if not self.operation or not isinstance(self.outcome, JobOutcome):
            raise ValueError("A job result requires an operation and a valid outcome.")
        if min(self.processed, self.succeeded, self.total, self.error_count) < 0:
            raise ValueError("Job result counts cannot be negative.")
        if self.succeeded > self.processed or self.processed > self.total:
            raise ValueError("Job result counts must satisfy succeeded <= processed <= total.")
        object.__setattr__(self, "counts", dict(self.counts))


# One wording for "how do I undo this?" in every completion summary.
UNDO_HINTS = {
    "preview": "No files were changed.",
    "moves": "To undo, use History / Recovery on the top bar.",
    "copies": "Original files were kept. Copies have no automatic undo; delete any you don't want.",
    "favorites": "To undo Favorites, choose Undo last batch.",
}


def undo_hint(kind):
    return UNDO_HINTS[kind]


def format_progress(progress):
    percent = progress.completed * 100 / progress.total
    text = (
        f"{progress.phase}: {progress.completed:,} of {progress.total:,} "
        f"{progress.unit} ({percent:.0f}%)"
    )
    if progress.latest:
        text += f"; latest: {progress.latest}"
    return text


def format_job_summary(result):
    action = "Checked" if result.preview else "Processed"
    text = f"{action}: {result.processed:,} of {result.total:,} supported files."
    if result.processed < result.total:
        text += f"\nNot processed in this run: {result.total - result.processed:,}."
    if result.error_count:
        text += f"\nIssues reported: {result.error_count:,}. See Activity for details."
    unchecked = result.counts.get("Audio type checks unavailable", 0)
    if unchecked:
        text += (
            f"\nAudio type could not be checked for {unchecked:,} sounds; explicit tags and "
            "existing type clues were used. See Activity for details."
        )
    held = result.counts.get("Audio categories need review", 0)
    if held:
        text += (
            f"\nLeft in place for category review: {held:,}. "
            "Listen and tag these sounds, or add an override, then run again. See Activity for details."
        )
    renamed = result.counts.get("Samples moved to Needs review", 0)
    imported_review = result.counts.get("Samples imported to Needs review", 0)
    if imported_review:
        text += (
            f"\n{'Would import' if result.preview else 'Imported'} into Samples / Needs review: "
            f"{imported_review:,}. No sound category was assigned; source subfolders are preserved. "
            "Use Review sound categories to review these sounds."
        )
    if renamed:
        text += (
            f"\nSamples placed in Needs review: {renamed:,} "
            "(folder name only; no sound category was assigned)."
        )
    reused = result.counts.get("Cached sound fingerprints reused", 0)
    new = result.counts.get("New sound fingerprints", 0)
    if reused or new:
        text += f"\nSound fingerprints reused: {reused:,}; newly analyzed: {new:,}."
    kind = "preview" if result.preview else "copies" if result.copy_mode else "moves"
    text += "\n" + undo_hint(kind)
    return text
