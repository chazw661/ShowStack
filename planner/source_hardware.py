"""Source Hardware options: a shared list plus one list per account.

A SourceHardwareOption with no owner is global: every account's Console page
offers it, and only superusers change it. A row with an owner belongs to that
account and is offered only on the shows that user owns. "The account" is
always the CURRENT project's owner, never the logged-in user: an editor adds
to the list of the show they are working on.

Inputs store the label as text (ConsoleInput.source_hardware has no FK), so
nothing here can change an existing show.
"""

from django.db.models import Q

ADDED_ORDER = 9999     # an added option goes to the end of its list


def account(request):
    """The user whose list the current project reads and adds to, or None."""
    project = getattr(request, 'current_project', None)
    return project.owner if project is not None else None


def visible(owner):
    """Q for the rows an account sees: the global ones and its own."""
    if owner is None:
        return Q(owner__isnull=True)
    return Q(owner__isnull=True) | Q(owner=owner)


def labels(owner):
    """The picker's labels: the global list in its order, then the account's
    own by name. A label in both is listed once."""
    from planner.models import SourceHardwareOption

    rows = SourceHardwareOption.objects.filter(visible(owner)).values_list('label', 'owner_id', 'sort_order')
    shared = sorted((r for r in rows if r[1] is None), key=lambda r: (r[2], r[0]))
    own = sorted((r for r in rows if r[1] is not None), key=lambda r: r[0].casefold())
    return list(dict.fromkeys(r[0] for r in shared + own))


def normalise(label):
    """What two spellings of one thing share: letters and digits only, case
    ignored. "RUIO16", "RUIO-16" and "ruio 16" are the same key."""
    return ''.join(ch for ch in (label or '').casefold() if ch.isalnum())


def match(label, owner, exclude=None):
    """The row this account already sees under another spelling of ``label``,
    or None. A global row wins over the account's own. A label with no letter
    or digit ("+", "-") only matches itself."""
    from planner.models import SourceHardwareOption

    label = (label or '').strip()
    key = normalise(label)
    rows = SourceHardwareOption.objects.filter(visible(owner))
    if exclude is not None:
        rows = rows.exclude(pk=exclude)
    hits = [row for row in rows
            if (normalise(row.label) == key if key else row.label == label)]
    hits.sort(key=lambda row: (row.owner_id is not None, row.sort_order, row.label))
    return hits[0] if hits else None


def add(label, owner):
    """(option, created): the matching row the account already sees, else a
    new row of its own at the end of its list."""
    from planner.models import SourceHardwareOption

    label = (label or '').strip()
    hit = match(label, owner)
    if hit is not None:
        return hit, False
    return SourceHardwareOption.objects.create(
        label=label, owner=owner, sort_order=ADDED_ORDER), True
