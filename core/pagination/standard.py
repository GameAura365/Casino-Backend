"""
Standardized Pagination Classes.
"""
from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response


def paginated_response(paginator, page_data, message="Data retrieved successfully."):
    """Wraps paginated data in the standard envelope."""
    return Response({
        "success": True,
        "message": message,
        "data": {
            "count": paginator.page.paginator.count,
            "total_pages": paginator.page.paginator.num_pages,
            "current_page": paginator.page.number,
            "results": page_data
        }
    })


class StandardPagination(PageNumberPagination):
    page_size = 20
    page_size_query_param = 'page_size'
    max_page_size = 100


class LargePagination(PageNumberPagination):
    page_size = 50
    page_size_query_param = 'page_size'
    max_page_size = 200

