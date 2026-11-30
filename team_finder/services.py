from django.core.paginator import Paginator

from .constants import PAGE_SIZE


def paginate(request, queryset):
    return Paginator(queryset, PAGE_SIZE).get_page(request.GET.get('page'))
