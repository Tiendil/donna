from donna.machine.context import execution_context
from donna.protocol import JournalCell


def journal_cell(*, message: str, actor_id: str | None) -> JournalCell:
    """Capture the execution context when the event occurs."""
    execution = execution_context.get()

    return JournalCell(
        message=message,
        actor_id=actor_id,
        current_task_id=execution.current_task_id,
        current_work_unit_id=execution.current_work_unit_id,
        current_operation_id=execution.current_operation_id,
    )
