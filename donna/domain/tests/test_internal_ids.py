from donna.domain.internal_ids import ActionRequestId, TaskId, WorkUnitId


class TestWorkUnitId:
    def test_build__uses_work_unit_prefix(self) -> None:
        assert WorkUnitId.build(1) == "WU-1-b"


class TestActionRequestId:
    def test_build__uses_action_request_prefix(self) -> None:
        assert ActionRequestId.build(1) == "AR-1-b"


class TestTaskId:
    def test_build__uses_task_prefix(self) -> None:
        assert TaskId.build(1) == "T-1-b"
