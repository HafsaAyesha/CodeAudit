"""A labelled function sample of the AI-Defect dataset (Module 10, FR19)."""

from dataclasses import dataclass, field

NO_DEFECT = "NO_DEFECT"


@dataclass
class Sample:
    id: str
    task_id: str
    code: str
    label: str  # an ML rule id, or NO_DEFECT
    source: str = ""  # benchmark | llm | mutation
    annotations: dict[str, str] = field(default_factory=dict)  # annotator -> label

    def as_dict(self) -> dict:
        return {
            "id": self.id,
            "task_id": self.task_id,
            "code": self.code,
            "label": self.label,
            "source": self.source,
            "annotations": self.annotations,
        }
