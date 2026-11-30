from .validators import validate_github_url


class GitHubUrlMixin:
    def clean_github_url(self):
        github_url = self.cleaned_data['github_url']
        validate_github_url(github_url)
        return github_url
