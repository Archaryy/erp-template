from contextvars import ContextVar

from django.db.models.signals import m2m_changed, post_delete, post_save, pre_save

_current_user = ContextVar("current_user", default=None)

IGNORED_FIELDS = {"last_login", "updated_at"}  # change constantly, not interesting
SECRET_FIELDS = {"password"}                   # never store the value
_hidden = {}  # model -> its own fields whose value is never stored


def set_current_user(user):
    return _current_user.set(user)


def reset_current_user(token):
    _current_user.reset(token)


def _actor_id():
    user = _current_user.get()
    if user is not None and user.is_authenticated:
        return user.pk
    return None


def _snapshot(instance):
    data = {}
    for field in instance._meta.concrete_fields:
        if field.name in IGNORED_FIELDS:
            continue
        value = getattr(instance, field.attname)
        data[field.name] = "" if value is None else str(value)
    return data


def _write(action, instance, changes):
    from .models import AuditLog

    AuditLog.objects.create(
        user_id=_actor_id(),
        action=action,
        model_name=instance.__class__.__name__,
        object_id=str(instance.pk),
        object_repr=str(instance)[:200],
        changes=changes,
    )


def _before_save(sender, instance, **kwargs):
    instance._audit_old = None
    if instance.pk:
        old = sender.objects.filter(pk=instance.pk).first()
        if old:
            instance._audit_old = _snapshot(old)


def _after_save(sender, instance, created, **kwargs):
    new = _snapshot(instance)
    if created:
        changes = {k: [None, v] for k, v in new.items() if v != ""}
        action = "created"
    else:
        old = getattr(instance, "_audit_old", None) or {}
        changes = {k: [old.get(k, ""), v] for k, v in new.items() if old.get(k, "") != v}
        action = "updated"
    for secret in (SECRET_FIELDS | _hidden.get(sender, set())) & changes.keys():
        changes[secret] = ["***", "***"]
    if changes:
        _write(action, instance, changes)


def _after_delete(sender, instance, **kwargs):
    _write("deleted", instance, {})


def _roles_changed(sender, instance, action, reverse, pk_set, **kwargs):
    if reverse or action not in ("post_add", "post_remove") or not pk_set:
        return
    from django.contrib.auth.models import Group

    names = ", ".join(Group.objects.filter(pk__in=pk_set).values_list("name", flat=True))
    if action == "post_add":
        _write("updated", instance, {"role added": ["", names]})
    else:
        _write("updated", instance, {"role removed": [names, ""]})


def _keys_changed(sender, instance, action, reverse, pk_set, **kwargs):
    """What a role (or one person) may do has changed."""
    if reverse or action not in ("post_add", "post_remove") or not pk_set:
        return
    from django.contrib.auth.models import Permission

    from .role_keys import LABELS

    names = "; ".join(sorted(
        LABELS.get(f"{p.content_type.app_label}.{p.codename}", p.name)
        for p in Permission.objects.filter(pk__in=pk_set).select_related("content_type")
    ))
    _write("updated", instance, {"may now": ["", names]} if action == "post_add" else {"may no longer": [names, ""]})


def register(*models, hide=()):
    """Start logging changes for these models. A change to a field in `hide` is logged as ***."""
    for model in models:
        _hidden[model] = set(hide)
        name = model.__name__
        pre_save.connect(_before_save, sender=model, dispatch_uid=f"audit_pre_{name}")
        post_save.connect(_after_save, sender=model, dispatch_uid=f"audit_post_{name}")
        post_delete.connect(_after_delete, sender=model, dispatch_uid=f"audit_del_{name}")


def register_keys(*through_models):
    for through in through_models:
        m2m_changed.connect(_keys_changed, sender=through, dispatch_uid=f"audit_keys_{through.__name__}")


def register_user_roles(user_model):
    m2m_changed.connect(
        _roles_changed, sender=user_model.groups.through, dispatch_uid="audit_user_roles"
    )