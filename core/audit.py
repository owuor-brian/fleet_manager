"""Append-only audit log (FR-A1 to FR-A4).

Every save or delete of an audited model writes one AuditLog row with the
actor, the action and the values before and after. The actor is the signed-in
user for web requests (set by AuditActorMiddleware) or whoever is named with
``acting_as``; with no actor the row is a system action (webhooks, breach
alerts, scheduled jobs).

Bulk ``QuerySet.update()`` skips Django signals, so audited models are always
changed with ``save()`` in this codebase.
"""
from __future__ import annotations

import contextvars
import functools
import json
import uuid
from contextlib import contextmanager
from typing import Any

from django.core.serializers.json import DjangoJSONEncoder
from django.db import connection
from django.db.models.signals import post_delete, post_save, pre_save

_actor: contextvars.ContextVar = contextvars.ContextVar("audit_actor", default=None)
_purge: contextvars.ContextVar = contextvars.ContextVar("audit_allow_purge", default=False)

# Fields never copied into the audit log.
GLOBAL_EXCLUDE = {"password", "last_login"}
MODEL_EXCLUDE = {"geofences": {"geojson"}}


def current_actor():
    return _actor.get()


@contextmanager
def acting_as(user):
    """Attribute every audited change inside the block to ``user`` (None = system)."""
    token = _actor.set(user if (user is not None and getattr(user, "is_authenticated", False)) else None)
    try:
        yield
    finally:
        _actor.reset(token)


def audited_as_user(fn):
    """Service functions take the acting user first; credit their changes to them."""

    @functools.wraps(fn)
    def wrapper(user, *args, **kwargs):
        with acting_as(user):
            return fn(user, *args, **kwargs)

    return wrapper


def purge_allowed() -> bool:
    return _purge.get()


@contextmanager
def allow_purge():
    """Lift the append-only guards for a deliberate clean-up (demo data removal).

    On PostgreSQL the database triggers check the ``fleet.allow_purge``
    setting, which is set only for the current transaction.
    """
    token = _purge.set(True)
    try:
        if connection.vendor == "postgresql":
            with connection.cursor() as cur:
                cur.execute("select set_config('fleet.allow_purge', 'on', true)")
        yield
    finally:
        _purge.reset(token)


def _json_safe(data: dict[str, Any]) -> dict[str, Any]:
    return json.loads(json.dumps(data, cls=DjangoJSONEncoder))


def snapshot(instance) -> dict[str, Any]:
    table = instance._meta.db_table
    skip = GLOBAL_EXCLUDE | MODEL_EXCLUDE.get(table, set())
    data = {}
    for field in instance._meta.concrete_fields:
        if field.name in skip or field.attname in skip:
            continue
        value = getattr(instance, field.attname)
        if isinstance(value, uuid.UUID):
            value = str(value)
        data[field.attname] = value
    return _json_safe(data)


def _entity_id(instance) -> str:
    return str(instance.pk)


def record(action: str, entity: str, entity_id: str | None, before=None, after=None, actor=None) -> None:
    from core.models import AuditLog

    who = actor if actor is not None else current_actor()
    AuditLog.objects.create(
        actor_id=getattr(who, "pk", None),
        actor_kind="user" if who is not None else "system",
        action=action,
        entity=entity,
        entity_id=entity_id,
        before=before,
        after=after,
    )


def _pre_save(sender, instance, raw=False, **kwargs):
    if raw:
        return
    instance._audit_before = None
    if instance._state.adding or instance.pk is None:
        return
    try:
        old = sender._base_manager.get(pk=instance.pk)
    except sender.DoesNotExist:
        return
    instance._audit_before = snapshot(old)


def _post_save(sender, instance, created, raw=False, **kwargs):
    if raw or purge_allowed():
        return
    after = snapshot(instance)
    before = getattr(instance, "_audit_before", None)
    if not created and before == after:
        return
    record(
        "insert" if created else "update",
        sender._meta.db_table,
        _entity_id(instance),
        before=None if created else before,
        after=after,
    )


def _post_delete(sender, instance, **kwargs):
    if purge_allowed():
        return  # demo data removal: its rows are being erased, not changed
    record("delete", sender._meta.db_table, _entity_id(instance), before=snapshot(instance))


def register(*models) -> None:
    for model in models:
        uid = f"audit-{model._meta.label_lower}"
        pre_save.connect(_pre_save, sender=model, dispatch_uid=f"{uid}-pre")
        post_save.connect(_post_save, sender=model, dispatch_uid=f"{uid}-post")
        post_delete.connect(_post_delete, sender=model, dispatch_uid=f"{uid}-del")
