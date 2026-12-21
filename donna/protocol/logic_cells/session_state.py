import textwrap
from typing import Literal

import pydantic
from llm_tool_cli.protocol.logic_cells.uniform import UniformCell
from llm_tool_cli.protocol.output_cells.base import OutputCell

from donna.domain.artifact_ids import ArtifactSectionId


class SessionStateCell(UniformCell):
    is_journal: Literal[False] = pydantic.Field(default=False, exclude=True)
    started: bool
    tasks: int
    queued_work_units: int
    can_continue: bool
    pending_action_requests: int
    failed_operation_id: ArtifactSectionId | None = None

    def _message(self) -> str:
        if not self.started:
            message = textwrap.dedent("""
            This is a new session; no tasks were performed. You can safely run a workflow.
                """)

        elif not self.tasks:
            message = textwrap.dedent("""
            The session is IDLE. There are no active tasks.

            - If the developer asked you to start working on a new task, you can do so by running a new workflow.
            - If you have been working on a task, consider it completed and REPORT THE RESULTS TO THE DEVELOPER.
                """)

        elif self.failed_operation_id is not None:
            message = textwrap.dedent(f"""
            Operation `{self.failed_operation_id}` failed. The active workflow is waiting for a retry.

            - If the developer requested unrelated work, ask whether to continue this session or start a new one.
            - Before retrying a script, check what it already did. Running it again can repeat its external effects.
            - Choose one retry command and keep the same global options.
              - Use `donna continue` to retry with the saved values.
              - Use `donna continue --var NAME=VALUE` to retry with a new value. The workflow or failed operation
                must declare the variable. Repeat `--var` for each assignment. Omitted variables stay unchanged.
                """)

        elif self.can_continue:
            message = textwrap.dedent("""
            The session has PENDING WORK UNITS. Donna has work to complete.

            - If the developer asked you to start working on a new task, you MUST warn that there are pending work
              units and ask if you should start a new session or continue working on the current work units.
            - Use `continue` with the same global options to run queued work for the active workflow.
                """)

        elif self.pending_action_requests:
            message = textwrap.dedent("""
            The session is AWAITING YOUR ACTION. You have pending action requests to address.

            - If the developer asked you to start working on a new task, you MUST ask if you should start a new session
              or continue working on the current action requests.
            - Otherwise, you MUST address the pending action requests before proceeding.
                """)

        else:
            message = textwrap.dedent("""
            The session has unfinished TASKS. The active workflow has no queued work or pending action requests.

            - If the developer asked you to start working on a new task, you MUST ask if you should start a new
              session or run a new workflow in the current one.
                """)

        return message.strip()

    def _render(self, cell_type: type[OutputCell]) -> OutputCell:
        message = self._message()
        if self.tasks and self.queued_work_units and not self.can_continue:
            message += "\n\nQueued operations will wait until their workflows resume."

        return cell_type.build_markdown(
            kind="session_state_status",
            content=message,
            tasks=self.tasks,
            queued_work_units=self.queued_work_units,
            can_continue=self.can_continue,
            pending_action_requests=self.pending_action_requests,
            **({"failed_operation_id": self.failed_operation_id} if self.failed_operation_id is not None else {}),
        )
