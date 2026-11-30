from .models import Project


def get_projects():
    return Project.objects.select_related('owner').prefetch_related('participants')
