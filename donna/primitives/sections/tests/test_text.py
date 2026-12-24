from donna.domain.ids import SectionId
from donna.machine.tests import make as machine_make
from donna.primitives.sections.text import Text


class TestText:
    def test_describe_control_flow__excludes_text(self) -> None:
        text = machine_make.artifact_section(id=SectionId("notes"))
        artifact = machine_make.artifact([text])

        assert Text().describe_control_flow(artifact, text.id).unwrap() is None
