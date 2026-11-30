from urllib.parse import urlsplit

from django.core.exceptions import ValidationError


def validate_github_url(value):
    if not value:
        return
    url = urlsplit(value)
    if url.scheme not in ('http', 'https') or url.hostname != 'github.com':
        raise ValidationError('Укажите ссылку на сайт github.com.')
