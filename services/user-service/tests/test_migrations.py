from alembic import command
from alembic.config import Config
from sqlalchemy import Engine


def test_models_match_migrations(engine: Engine, alembic_config: Config):
    # Fails when a model changed without a migration (the same check as `alembic check`).
    command.check(alembic_config)


def test_migrations_downgrade_and_upgrade_cleanly(engine: Engine, alembic_config: Config):
    command.downgrade(alembic_config, "base")
    command.upgrade(alembic_config, "head")
