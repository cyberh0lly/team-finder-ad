from django.contrib import admin
from django.test import Client, TestCase
from django.urls import reverse

from users.models import User

from .models import Project


class ProjectTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user(
            email='owner@example.com', name='Анна', surname='Иванова', avatar='avatars/a.png',
        )
        cls.member = User.objects.create_user(
            email='member@example.com', name='Пётр', surname='Петров', avatar='avatars/p.png',
        )
        cls.project = Project.objects.create(name='Команда', owner=cls.owner)
        cls.project.participants.add(cls.owner)
        cls.detail_url = reverse('projects:project_detail', args=[cls.project.pk])
        cls.edit_url = reverse('projects:edit_project', args=[cls.project.pk])
        cls.complete_url = reverse('projects:complete_project', args=[cls.project.pk])
        cls.join_url = reverse('projects:toggle_participate', args=[cls.project.pk])

    def test_creation(self):
        self.client.force_login(self.owner)
        response = self.client.post(reverse('projects:create_project'), {
            'name': 'Новый проект', 'description': 'Описание', 'status': 'open',
            'owner': self.member.pk, 'participants': [self.member.pk],
        })
        project = Project.objects.get(name='Новый проект')
        self.assertRedirects(response, reverse('projects:project_detail', args=[project.pk]))
        self.assertEqual(project.owner, self.owner)
        self.assertEqual(project.description, 'Описание')
        self.assertQuerySetEqual(project.participants.all(), [self.owner])

    def test_form_validation(self):
        self.client.force_login(self.owner)
        for field, value in (('name', ''), ('status', 'bad'),
                             ('github_url', 'https://github.com.example.com')):
            with self.subTest(field=field):
                data = {'name': 'Не сохранится', 'status': 'open', field: value}
                for url in (reverse('projects:create_project'), self.edit_url):
                    response = self.client.post(url, data)
                    self.assertIn(field, response.context['form'].errors)
                self.project.refresh_from_db()
                self.assertEqual(self.project.name, 'Команда')
                self.assertEqual(Project.objects.count(), 1)

    def test_editing(self):
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(self.edit_url).context['form'].instance, self.project)
        response = self.client.post(self.edit_url, {
            'name': 'Изменённый проект', 'description': 'Новое описание', 'status': 'open',
            'github_url': 'https://github.com/example/project', 'owner': self.member.pk,
        })
        self.assertRedirects(response, self.detail_url)
        self.project.refresh_from_db()
        self.assertEqual(self.project.name, 'Изменённый проект')
        self.assertEqual(self.project.owner, self.owner)
        self.assertQuerySetEqual(self.project.participants.all(), [self.owner])

    def test_completion(self):
        self.client.force_login(self.owner)
        response = self.client.post(self.complete_url)
        self.assertEqual(response.json(), {'status': 'ok', 'project_status': 'closed'})
        self.project.refresh_from_db()
        self.assertEqual(self.project.status, 'closed')
        self.assertEqual(self.project.name, 'Команда')
        self.assertEqual(self.client.post(self.complete_url).status_code, 400)
        self.assertNotContains(self.client.get(self.detail_url), 'id="complete-project-btn"')

    def test_non_owner_cannot_manage_project(self):
        self.client.force_login(self.member)
        for url, method in ((self.edit_url, self.client.get), (self.edit_url, self.client.post),
                            (self.complete_url, self.client.post)):
            with self.subTest(url=url, method=method.__name__):
                self.assertEqual(
                    method(url, {'name': 'Взлом', 'status': 'closed'}).status_code, 403)
        self.project.refresh_from_db()
        self.assertEqual((self.project.name, self.project.status), ('Команда', 'open'))

    def test_anonymous_restrictions(self):
        for url in (reverse('projects:create_project'), self.edit_url):
            for method in (self.client.get, self.client.post):
                with self.subTest(url=url, method=method.__name__):
                    self.assertRedirects(method(url), f'{reverse("users:login")}?next={url}')
        for url in (self.complete_url, self.join_url):
            self.assertEqual(self.client.post(url).status_code, 403)
        self.assertEqual(Project.objects.count(), 1)
        self.assertQuerySetEqual(self.project.participants.all(), [self.owner])

    def test_join_and_leave(self):
        self.client.force_login(self.member)
        for participating in (True, False):
            with self.subTest(participating=participating):
                response = self.client.post(self.join_url, {'user_id': self.owner.pk})
                self.assertEqual(response.json(), {'status': 'ok', 'participating': participating})
                self.assertEqual(
                    self.project.participants.filter(pk=self.member.pk).exists(), participating,
                )
                self.assertTrue(self.project.participants.filter(pk=self.owner.pk).exists())
                text = 'Отказаться от участия' if participating else 'Участвовать'
                self.assertContains(self.client.get(self.detail_url), text)

    def test_closed_project(self):
        self.project.status = 'closed'
        self.project.save()
        self.client.force_login(self.member)
        self.assertEqual(self.client.post(self.join_url).status_code, 400)
        self.assertFalse(self.project.participants.filter(pk=self.member.pk).exists())
        self.project.participants.add(self.member)
        self.assertEqual(self.client.post(self.join_url).json()['participating'], False)
        self.assertFalse(self.project.participants.filter(pk=self.member.pk).exists())

    def test_owner_and_get_cannot_change_membership(self):
        self.client.force_login(self.owner)
        self.assertEqual(self.client.post(self.join_url).status_code, 403)
        for url in (self.join_url, self.complete_url):
            self.assertEqual(self.client.get(url).status_code, 405)
        self.project.refresh_from_db()
        self.assertEqual(self.project.status, 'open')
        self.assertQuerySetEqual(self.project.participants.all(), [self.owner])

    def test_list_sorting_pagination_and_empty_state(self):
        projects = [Project.objects.create(name=f'Проект {i}', owner=self.owner) for i in range(13)]
        url = reverse('projects:project_list')
        self.assertRedirects(self.client.get(reverse('home')), url)
        response = self.client.get(url)
        self.assertEqual(list(response.context['page_obj']), projects[::-1][:12])
        self.assertNotContains(response, reverse('projects:create_project'))
        response = self.client.get(url, {'page': 2})
        self.assertEqual(list(response.context['page_obj']), [projects[0], self.project])
        Project.objects.all().delete()
        self.assertContains(self.client.get(url), 'Пока нет проектов')

    def test_details_and_owner_controls(self):
        response = self.client.get(self.detail_url)
        for value in ('Команда', 'Анна Иванова', self.owner.avatar.url):
            self.assertContains(response, value)
        self.assertNotContains(response, self.edit_url)
        self.client.force_login(self.owner)
        self.assertContains(self.client.get(self.detail_url), self.edit_url)
        self.assertEqual(
            self.client.get(reverse('projects:project_detail', args=[999999])).status_code, 404,
        )

    def test_csrf_protection(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.owner)
        for url in (reverse('projects:create_project'), self.edit_url, self.complete_url):
            self.assertEqual(client.post(url, {}).status_code, 403)
        client.force_login(self.member)
        self.assertEqual(client.post(self.join_url).status_code, 403)
        self.assertQuerySetEqual(self.project.participants.all(), [self.owner])

    def test_administration(self):
        self.assertTrue(admin.site.is_registered(Project))
        self.owner.is_staff = True
        self.owner.save()
        self.client.force_login(self.owner)
        url = reverse('admin:projects_project_add')
        self.assertEqual(self.client.get(url).status_code, 403)
        self.owner.is_superuser = True
        self.owner.save()
        response = self.client.post(url, {
            'name': 'Административный проект', 'owner': self.owner.pk,
            'status': 'open', 'participants': [self.member.pk],
        })
        self.assertEqual(response.status_code, 302)
        project = Project.objects.get(name='Административный проект')
        self.assertCountEqual(project.participants.all(), [self.owner, self.member])
