# Built-in imports
import unicodedata
from collections import defaultdict
from datetime import datetime, timezone

from django.db.models import Count

# Imports from other apps
from .models import PageHit

static_items = {
    # Item-pks here are sentinel negatives — they don't reference a real
    # row in items_item, they just keep PageHit's `item_pk` column distinct
    # per static surface so the admin's date_hierarchy / list_filter still
    # group cleanly. Filtering by `item=` is the canonical way to slice
    # static-page traffic; `item_pk` is just an extra coordinate.
    "lit-main-page": -1,
    "haystack_search": -2,
    "lit-about-page": -3,
    "lit-show-all-items": -4,
    "lit-show-all-tags": -5,
    "lit-tag-page": -6,
    "lit-author-page": -7,
    "lit-year-page": -8,
    "lit-journal-page": -9,
}

PROFANITIES_LIST = (
    "asshat",
    "asshead",
    "asshole",
    "cunt",
    "fuck",
    "gook",
    "nigger",
    "shit",
)


def create_hit(request, item, extra_info=None):
    """
    Given a Django ``request`` object, create an entry in the DB for the hit.

    Two dispatch branches on ``item``:

    - **int**: written as ``(item="item", item_pk=<int>)`` so the
      per-``Item`` counters aggregate cleanly in ``get_pagehits``.
    - **str**: written as ``(item=<str>, item_pk=<sentinel or 0>)``.
      ``static_items.get(item, 0)`` looks the string up in the
      module-level ``static_items`` map: mapped keys get their sentinel
      negative ``item_pk`` (see the table above), unmapped keys still
      **write**, but with ``item_pk=0``. That fallback quietly pollutes
      the audit log with a shared zero coordinate and no
      ``item_pk`` gap to distinguish surfaces, so callers passing
      free-form strings should register the surface in
      ``static_items`` first.

    Anything else is refused silently (no row written) rather than
    raising a 500.

    Phase 4 trimmed PII storage: ``ua_string`` and ``ip_address`` were
    dropped from the PageHit schema, so the only data captured per hit is
    (item, item_pk, datetime, extra_info). The ``request`` argument is
    kept on the signature so callers don't all have to change at once,
    even though the body no longer reads it.
    """
    del request  # captured for signature stability; PII trim drops use of it
    if extra_info is None:
        extra_info = ""

    if isinstance(item, int):
        page_hit = PageHit(item="item", item_pk=item, extra_info=extra_info)
    elif isinstance(item, str):
        page_hit = PageHit(item=item, item_pk=static_items.get(item, 0), extra_info=extra_info)
    else:
        return  # unknown item type; refuse silently rather than 500

    page_hit.save()


def get_search_hits():
    """
    Returns a list of tuples of the form:  [(n_hits, "search term"), ....]
    sorted in **descending order by n_hits** (most-searched terms first).
    Ties on ``n_hits`` are broken by descending search-term string.

    Search terms are NFKD-normalised, ASCII-folded, lowercased, and stripped
    before counting; terms in ``PROFANITIES_LIST`` are excluded.
    """
    page_hits = PageHit.objects.filter(item_pk=static_items["haystack_search"])
    hits_by_search = defaultdict(int)

    for extra_info, n_hits in page_hits.values_list("extra_info").annotate(n_hits=Count("pk")):
        term = unicodedata.normalize("NFKD", extra_info or "").encode("ascii", "ignore").decode("ascii")
        term = term.strip().lower()
        if term not in PROFANITIES_LIST:
            hits_by_search[term] += n_hits

    hit_counts = sorted((value, key) for (key, value) in hits_by_search.items())
    hit_counts.reverse()
    return hit_counts


def get_pagehits(item, start_date=None, end_date=None, item_pk=None):
    """
    Counts page hits in the closed window ``[start_date, end_date]``
    (both endpoints inclusive; defaults span all time).

    With ``item_pk=None`` (default), aggregates hits across every item of
    type ``"item"`` and returns a list of tuples ``[(n_hits, pk), ...]``
    sorted in **descending order by n_hits** (most-viewed items first).
    Ties on ``n_hits`` are broken by descending ``pk``. An item that was
    deleted since keeps its hits, so a ``pk`` may no longer exist.

    With ``item_pk`` set, restricts the count to that single ``(item, item_pk)``
    pair and returns the total page-view count as an integer.

    Note: the ``item`` argument is ignored when ``item_pk`` is None - the
    aggregate query is hard-coded to ``item="item"``.
    """
    if start_date is None:
        start_date = datetime(1, 1, 1, tzinfo=timezone.utc)

    if end_date is None:
        end_date = datetime(9999, 12, 31, tzinfo=timezone.utc)

    # Aggregate hits across every "item"-typed PageHit row in the window.
    if item_pk is None:
        page_hits = PageHit.objects.filter(item="item").filter(datetime__gte=start_date).filter(datetime__lte=end_date)
    else:
        page_hits = (
            PageHit.objects.filter(item=item)
            .filter(datetime__gte=start_date)
            .filter(datetime__lte=end_date)
            .filter(item_pk=item_pk)
        )

        return page_hits.count()

    hits_by_pk = page_hits.values("item_pk").annotate(n_hits=Count("pk"))
    return list(hits_by_pk.order_by("-n_hits", "-item_pk").values_list("n_hits", "item_pk"))
