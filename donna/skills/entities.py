import enum


class SkillDocument(enum.StrEnum):
    usage = "usage"
    configuration = "configuration"
    initialization = "initialization"
    migrations = "migrations"
    workflows = "workflows"
    templates = "templates"
