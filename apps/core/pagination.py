"""Paging for every list page: one place, so every list behaves the same.

YOUR TURN: replace the two TODO blocks below. Cheat sheet at the bottom.
"""
from django.core.paginator import Paginator

PAGE_SIZE = 25


def paginate(request, queryset, per_page=PAGE_SIZE):
    """Return ONE page of `queryset`, chosen by the ?page=N part of the address.

    Rules:
      - no ?page, or ?page=abc      -> page 1
      - ?page=999 (too big)         -> the last page
      - it must never crash on a weird address
    """
    paginator = Paginator(queryset, per_page)
    number = request.GET.get("page")
    return paginator.get_page(number)                # turn it back into text like q=acme&status=new


def keep_filters(request):
    """Return the current search/filter part of the address WITHOUT the page number.

    Example: address is  ?q=acme&status=new&page=3   ->  returns  "q=acme&status=new"
    The "Next" and "Previous" links add  &page=N  to this, so the search is not lost.
    """
    params = request.GET.copy()
    params.pop("page", None)
    return params.urlencode()
