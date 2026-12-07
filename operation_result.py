from dataclasses import dataclass, field


@dataclass(frozen=True)
class Attempt:
    tool: str
    ok: bool
    artifact: str = ""
    error_code: str = ""


@dataclass
class OperationResult:
    operation_id: str
    chat_id: str
    task_id: str
    attempts: list[Attempt] = field(default_factory=list)
    mechanical_status: str = "not_evaluated"
    semantic_status: str = "not_evaluated"

    def add(self, attempt):
        self.attempts.append(attempt)

    @property
    def successful_artifacts(self):
        return [x.artifact for x in self.attempts if x.ok and x.artifact]

    @property
    def status(self):
        return "succeeded" if self.successful_artifacts else ("failed" if self.attempts else "not_evaluated")

    def accepts_event(self, chat_id, task_id):
        return chat_id == self.chat_id and task_id == self.task_id

