from django.db.models import Count

from .models import Tag


def get_tag_uses():
    """
    Returns a list of tuples of the form:  [(n_uses, Tag.pk), ....]
    sorted in **descending order by n_uses** (most-used tags first).
    Ties on ``n_uses`` are broken by descending ``Tag.pk``. Tags without any
    item are left out.

    The tuple shape ``(n_uses, Tag.pk)`` is preserved so callers can re-sort
    with the builtin ``list.sort()`` if a different order is needed.
    """
    tags = Tag.objects.annotate(n_uses=Count("item")).filter(n_uses__gt=0)
    return list(tags.order_by("-n_uses", "-pk").values_list("n_uses", "pk"))
