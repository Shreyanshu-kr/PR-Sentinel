from typing import Optional

from app.core.config import Settings
from app.security.in_memory_store import InMemorySecurityStore
from app.security.redis_store import RedisSecurityStore
from app.security.store import SecurityStore


def resolve_security_store(
    app_settings: Settings,
    injected_store: Optional[SecurityStore] = None,
) -> tuple[SecurityStore, bool]:
    """Resolve the application SecurityStore and whether this app owns its lifecycle.

    Returns (store, owns_store). Never silently falls back from Redis to
    InMemorySecurityStore when REDIS_URL is configured.
    """
    if injected_store is not None:
        _enforce_production_guard(app_settings, injected_store)
        return injected_store, False

    if app_settings.redis_url:
        store = RedisSecurityStore.from_url(
            app_settings.redis_url,
            key_prefix=app_settings.redis_key_prefix,
            socket_timeout=app_settings.redis_socket_timeout,
            socket_connect_timeout=app_settings.redis_connect_timeout,
            max_connections=app_settings.redis_max_connections,
        )
        return store, True

    in_memory = InMemorySecurityStore()
    _enforce_production_guard(app_settings, in_memory)
    return in_memory, False


def _enforce_production_guard(app_settings: Settings, store: SecurityStore) -> None:
    """Reject InMemorySecurityStore in production unless explicitly opted in.

    ALLOW_IN_MEMORY_STORE_IN_PRODUCTION=true is strictly for an intentional
    single-worker deployment and does NOT detect or enforce worker count.
    """
    if (
        app_settings.environment == "production"
        and isinstance(store, InMemorySecurityStore)
        and not app_settings.allow_in_memory_store_in_production
    ):
        raise RuntimeError(
            "InMemorySecurityStore is not allowed in production without a configured "
            "REDIS_URL or injected shared SecurityStore. Set "
            "ALLOW_IN_MEMORY_STORE_IN_PRODUCTION=true ONLY for an intentional "
            "single-worker deployment."
        )
