from alembic import command
from alembic.config import Config


def test_migrations_are_reversible_and_match_the_models(
    alembic_config: Config, migrated: None
) -> None:
    command.downgrade(alembic_config, "base")
    command.upgrade(alembic_config, "head")
    command.check(alembic_config)
