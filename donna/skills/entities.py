import enum


class SkillDocument(enum.StrEnum):
    usage = "usage"
    configuration = "configuration"
    initialization = "initialization"
    migrations = "migrations"
    migration_1_to_2 = "migration-1-to-2"
    workflows = "workflows"
    templates = "templates"
