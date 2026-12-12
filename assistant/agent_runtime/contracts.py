"""Provider-neutral boundary. Session/job persistence belongs to the caller."""
from dataclasses import dataclass, field
from pathlib import Path
from threading import Event
from typing import Any, Callable, Literal, Protocol

EventHandler = Callable[[dict[str, Any]], None]
RunStatus = Literal['completed', 'failed', 'cancelled', 'yielded']

class RunCancellation(Event):
    """Distinguish an explicit owner stop from service shutdown/transport failure."""
    user_requested = False

    def request_user_cancel(self):
        self.user_requested = True
        self.set()

@dataclass(frozen=True)
class RunRequest:
    prompt: str
    cwd: str | Path
    model: str
    native_session_id: str | None = None
    config: dict[str, Any] = field(default_factory=dict)
    output_schema: str | Path | None = None
    images: tuple[str, ...] = ()
    context_only: bool = False

@dataclass(frozen=True)
class RunResult:
    native_session_id: str | None
    final_text: str
    status: RunStatus
    error: str | None = None
    usage: dict[str, Any] = field(default_factory=dict)

class HarnessAdapter(Protocol):
    # Store provider and native_session_id together. A native ID alone is not a
    # portable session ID and must never be passed to another provider.
    capabilities: dict[str, Any]

    def run(self, request: RunRequest, on_event: EventHandler,
            cancel_event: Event) -> RunResult: ...
