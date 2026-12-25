"""Alembic environment. Migrations run as the OWNER role (never the runtime role)."""
from sqlalchemy import create_engine

from aakshara.config import get_settings
from aakshara.models_all import Base  # noqa: F401  (imports every model)
from alembic import context

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    context.configure(url=get_settings().database_owner_url, target_metadata=target_metadata, literal_binds=True,
                      compare_type=True)
    with context.begin_transaction():
        context.run_migrations()


def _sync_registry_at_head(connection) -> None:
    """After an upgrade reaches head, write the feature registry (V4-31.01.01); the demo seed is not needed."""
    from sqlalchemy import inspect
    from sqlalchemy.orm import Session

    if not inspect(connection).has_table("feature_definition"):
        return
    if set(context.get_context().get_current_heads()) != set(context.script.get_heads()):
        return
    from aakshara.registry.sync import sync_registry

    with Session(bind=connection) as s:
        sync_registry(s)


def run_migrations_online() -> None:
    engine = create_engine(get_settings().database_owner_url)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata, compare_type=True)
        with context.begin_transaction():
            context.run_migrations()
            _sync_registry_at_head(connection)


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
