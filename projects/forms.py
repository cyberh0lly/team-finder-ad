from django import forms

from team_finder.constants import (
    PROJECT_NAME_MAX_LENGTH,
    PROJECT_STATUS_CLOSED,
    PROJECT_STATUS_OPEN,
)
from team_finder.validators import validate_github_url

from .models import Project


class ProjectForm(forms.ModelForm):
    class Meta:
        model = Project
        fields = ('name', 'description', 'github_url', 'status')
        labels = {
            'name': 'Название проекта',
            'description': 'Описание',
            'github_url': 'Ссылка на GitHub',
            'status': 'Статус',
        }
        error_messages = {
            'name': {
                'required': 'Введите название проекта.',
                'max_length': (
                    f'Название проекта не должно превышать {PROJECT_NAME_MAX_LENGTH} символов.'
                ),
            },
            'github_url': {'invalid': 'Введите корректную ссылку на GitHub.'},
            'status': {
                'required': 'Выберите статус проекта.',
                'invalid_choice': 'Выберите статус «Открыт» или «Закрыт».',
            },
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        labels = {PROJECT_STATUS_OPEN: 'Открыт', PROJECT_STATUS_CLOSED: 'Закрыт'}
        self.fields['status'].choices = [
            (value, labels.get(value, label))
            for value, label in Project._meta.get_field('status').choices
        ]

    def clean_github_url(self):
        github_url = self.cleaned_data['github_url']
        validate_github_url(github_url)
        return github_url
