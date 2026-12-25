from pathlib import Path
from typing import ClassVar

from llm_tool_cli.paths import ResolvedProjectPath

from donna.core import errors as core_errors
from donna.domain.artifact_ids import ArtifactId
from donna.domain.python_path import PythonPath
from donna.machine.errors import ArtifactValidationError
from donna.machine.templates import DirectiveEffect


class InternalError(core_errors.InternalError):
    """Base class for internal errors in donna.workspaces."""


class EnvironmentError(core_errors.EnvironmentError):
    """Base class for workspace environment errors."""


class OutputWriteFailed(EnvironmentError):
    code: str = "donna.workspaces.output_write_failed"
    message: str = "Could not write output to `{error.path}`. {error.reason}"
    ways_to_fix: list[str] = ["Choose a writable file in an existing directory."]
    path: Path
    reason: str


class SessionReadFailed(EnvironmentError):
    code: str = "donna.workspaces.session_read_failed"
    message: str = "Could not read the session file `{error.path}`. {error.reason}"
    ways_to_fix: list[str] = ["Check that the session path points to a regular file and that you can read it."]
    path: ResolvedProjectPath
    reason: str


class SessionWriteFailed(EnvironmentError):
    code: str = "donna.workspaces.session_write_failed"
    message: str = "Could not write the session file `{error.path}`. {error.reason}"
    ways_to_fix: list[str] = ["Check that you can write to the session directory and file."]
    path: ResolvedProjectPath
    reason: str


class ArtifactError(EnvironmentError):
    artifact_id: ArtifactId


class ArtifactUnreadable(ArtifactError):
    code: str = "donna.workspaces.artifact_unreadable"
    message: str = "Could not read `{error.artifact_id}`. {error.reason}"
    ways_to_fix: list[str] = ["Check file permissions and save the workflow as UTF-8."]
    reason: str


class ArtifactNotFound(ArtifactError):
    code: str = "donna.workspaces.artifact_not_found"
    message: str = "Artifact `{error.artifact_id}` does not exist"
    ways_to_fix: list[str] = [
        "Check the artifact id for typos.",
        "Ensure the artifact exists in the Donna project.",
    ]


class ArtifactMultipleFiles(ArtifactError):
    code: str = "donna.workspaces.artifact_multiple_files"
    message: str = "Artifact `{error.artifact_id}` has multiple source files"
    ways_to_fix: list[str] = [
        "Keep a single source file per artifact.",
    ]


class TemplateNotFound(ArtifactError):
    code: str = "donna.workspaces.template_not_found"
    message: str = "Template `{error.template}` could not be found while rendering `{error.artifact_id}`."
    ways_to_fix: list[str] = [
        "Check `@/` paths from the project root and other template names from the directories in `template_dirs`."
    ]
    template: str


class TemplateRenderFailed(ArtifactError):
    code: str = "donna.workspaces.template_render_failed"
    message: str = "Could not render `{error.artifact_id}`: {error.reason}."
    reason: str


class MarkdownError(EnvironmentError):
    artifact_id: ArtifactId | None = None


class MarkdownInvalidDirectiveAnalysis(MarkdownError):
    code: str = "donna.workspaces.markdown_invalid_directive_analysis"
    message: str = "Invalid directive analysis in `{error.artifact_id}`. {error.reason}"
    ways_to_fix: list[str] = ["Use a directive call in the template and leave its analysis marker unchanged."]
    reason: str


class ForbiddenDirectiveEffect(ArtifactValidationError):
    code: str = "donna.workspaces.forbidden_directive_effect"
    message: str = (
        "Section `{error.section_id}` of kind `{error.section_kind}` does not allow "
        "directives with the `{error.effect}` effect."
    )
    ways_to_fix: list[str] = ["Move transition directives to the body of a `donna.lib.request_action` section."]
    section_kind: PythonPath
    effect: DirectiveEffect


class TemplateDirectiveError(EnvironmentError):
    artifact_id: ArtifactId | None = None


class DirectiveContextMissing(TemplateDirectiveError):
    code: str = "donna.workspaces.directive_context_missing"
    message: str = "Directive `{error.directive_path}` needs the calling workflow's render context."
    ways_to_fix: list[str] = [
        "Add `with context` to imports of macros that call directives.",
        "Remove `without context` from includes that call directives.",
    ]
    directive_path: str


class DirectivePathIncomplete(TemplateDirectiveError):
    code: str = "donna.workspaces.directive_path_incomplete"
    message: str = "Directive path must include module and directive parts, got `{error.path}`."
    ways_to_fix: list[str] = ["Use a directive path with both module and directive names."]
    path: str


class DirectiveModuleNotImportable(TemplateDirectiveError):
    code: str = "donna.workspaces.directive_module_not_importable"
    message: str = "Directive module `{error.module_path}` is not importable."
    ways_to_fix: list[str] = [
        "Check the module path for typos.",
        "Ensure the module exists and is importable in the current environment.",
    ]
    module_path: str


class DirectiveNotAvailable(TemplateDirectiveError):
    code: str = "donna.workspaces.directive_not_available"
    message: str = "Directive `{error.module_path}.{error.directive_name}` is not available."
    ways_to_fix: list[str] = [
        "Check the directive name for typos.",
        "Ensure the directive is defined in the module.",
    ]
    module_path: str
    directive_name: str


class DirectiveNotDirective(TemplateDirectiveError):
    code: str = "donna.workspaces.directive_not_directive"
    message: str = "`{error.module_path}.{error.directive_name}` is not a directive."
    ways_to_fix: list[str] = [
        "Check the directive path for typos.",
        "Use directives in template calls and section kinds in the section's `kind` field.",
        "Ensure the referenced object is a `donna.machine.templates.Directive` instance.",
    ]
    module_path: str
    directive_name: str


class DirectiveUnexpectedError(TemplateDirectiveError):
    code: str = "donna.workspaces.directive_unexpected_error"
    message: str = "Unexpected error while applying directive `{error.directive_path}`: {error.details}"
    ways_to_fix: list[str] = [
        "Check the documentation for the directive to ensure correct usage.",
        "Ask the developer to help debug the issue.",
    ]
    directive_path: str
    details: str


class MarkdownUnsupportedCodeFormat(MarkdownError):
    code: str = "donna.workspaces.markdown_unsupported_code_format"
    message: str = "Unsupported config format `{error.format}` in section `{error.section_title}`."
    ways_to_fix: list[str] = [
        "Convert the block to TOML and mark it `toml donna` or `toml donna config`.",
    ]
    section_title: str
    format: str


class MarkdownMultipleH1Sections(MarkdownError):
    code: str = "donna.workspaces.markdown_multiple_h1_sections"
    message: str = "Multiple H1 sections are not supported"
    ways_to_fix: list[str] = [
        "Keep a single H1 section in the artifact.",
    ]


class MarkdownH1SectionMustBeFirst(MarkdownError):
    code: str = "donna.workspaces.markdown_h1_section_must_be_first"
    message: str = "H1 section must be the first section in the artifact"
    ways_to_fix: list[str] = [
        "Ensure the H1 section is the first section in the artifact.",
    ]


class MarkdownArtifactWithoutSections(MarkdownError):
    code: str = "donna.workspaces.markdown_artifact_without_sections"
    message: str = "Artifact MUST have at least one section"


class MarkdownInvalidSectionConfig(MarkdownError):
    code: str = "donna.workspaces.markdown_invalid_section_config"
    message: str = "Invalid `{error.field}`. {error.reason}"
    section_title: str
    field: str
    reason: str


class MarkdownMultipleConfigBlocksInSection(MarkdownError):
    code: str = "donna.workspaces.markdown_multiple_config_blocks_in_section"
    message: str = "Section `{error.section_title}` has multiple `donna config` blocks."
    ways_to_fix: list[str] = [
        "Keep only one config block (`toml donna` or `toml donna config`) per section.",
    ]
    section_title: str


class MarkdownMultipleScriptBlocksInSection(MarkdownError):
    code: str = "donna.workspaces.markdown_multiple_script_blocks_in_section"
    message: str = "Section `{error.section_title}` has multiple `donna script` blocks."
    ways_to_fix: list[str] = [
        "Keep only one `donna script` block per section.",
    ]
    section_title: str


class PrimitiveDoesNotSupportMarkdown(MarkdownError):
    code: str = "donna.workspaces.primitive_does_not_support_markdown"
    message: str = "Section kind {error.primitive_id} cannot construct a section from Markdown."
    ways_to_fix: list[str] = [
        "Choose a section kind that supports Markdown. For custom kinds, inherit "
        "`donna.workspaces.markdown_parser.MarkdownSectionMixin` alongside `donna.machine.primitives.Primitive`.",
    ]
    primitive_id: str


class MarkdownSectionsCountMismatch(InternalError):
    message_template: ClassVar[str] = (
        "Artifact `{artifact_id}` has {original_count} sections in the original render "
        "and {analyzed_count} sections in the analysis render."
    )
