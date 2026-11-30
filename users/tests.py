import os
from io import BytesIO, StringIO
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import urlencode

from django.contrib import admin
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client, SimpleTestCase, TestCase
from django.urls import reverse
from PIL import Image, ImageChops

from projects.forms import ProjectForm
from projects.models import Project

from .avatar import generate_avatar
from .forms import UserProfileForm
from .models import Skill, User


class AvatarTests(SimpleTestCase):
    def test_avatar_dimensions_padding_and_centering(self):
        for size in ((200, 200), (80, 80), (400, 400), (160, 80), (80, 160)):
            for name in ('Анна', 'Яна', 'Жанна', 'William'):
                for scale in (0.5, 2):
                    with self.subTest(size=size, name=name, scale=scale):
                        with patch('users.avatar.AVATAR_SIZE', size), patch(
                            'users.avatar.AVATAR_FONT_SCALE', scale,
                        ):
                            avatar = generate_avatar(name)
                        with Image.open(avatar) as image:
                            self.assertEqual(image.size, size)
                            self.assertEqual(image.format, 'PNG')
                            background = Image.new('RGB', size, (100, 120, 140))
                            bounds = ImageChops.difference(image, background).getbbox()
                            self.assertIsNotNone(bounds)
                            left, top, right, bottom = bounds
                            padding = int(min(size) * 0.1)
                            self.assertGreaterEqual(min(left, top), padding)
                            self.assertLessEqual(right, size[0] - padding)
                            self.assertLessEqual(bottom, size[1] - padding)
                            self.assertAlmostEqual((left + right) / 2, size[0] / 2, delta=2)
                            self.assertAlmostEqual((top + bottom) / 2, size[1] / 2, delta=2)
                            self.assertIn((255, 255, 255), image.getdata())

    def test_avatar_uses_first_uppercase_letter_and_supports_cyrillic(self):
        self.assertEqual(generate_avatar('анна').read(), generate_avatar('Алексей').read())
        avatars = [generate_avatar(name).read() for name in ('Анна', 'Борис', 'Жанна', 'Яна')]
        self.assertEqual(len(set(avatars)), 4)


class UserTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user(
            email='anna@example.com', password='Account-Secret-42!',
            name='Анна', surname='Смирнова', avatar='avatars/a.png',
        )
        cls.other = User.objects.create_user(
            email='other@example.com', name='Пётр', surname='Иванов',
            phone='89991234567', avatar='avatars/p.png',
        )
        cls.skill = Skill.objects.create(name='Python')
        cls.profile_url = reverse('users:user_detail', args=[cls.user.pk])
        cls.add_url = reverse('users:add_skill', args=[cls.user.pk])
        cls.remove_url = reverse('users:remove_skill', args=[cls.user.pk, cls.skill.pk])

    def setUp(self):
        media_root = self.enterContext(TemporaryDirectory())
        self.enterContext(self.settings(MEDIA_ROOT=media_root))

    def test_github_validation_in_both_forms(self):
        for form_class in (UserProfileForm, ProjectForm):
            for url, valid in (
                ('', True),
                ('http://github.com/example', True),
                ('https://github.com/example/project', True),
                ('https://github.com.example.com', False),
                ('https://example.com/github.com', False),
                ('ftp://github.com/example', False),
            ):
                with self.subTest(form=form_class.__name__, url=url):
                    form = form_class(data={
                        'name': 'Пример', 'surname': 'Фамилия',
                        'status': 'open', 'github_url': url,
                    })
                    self.assertEqual(form.is_valid(), valid, form.errors)
                    if not valid:
                        self.assertEqual(
                            form.errors['github_url'], ['Укажите ссылку на сайт github.com.'],
                        )

    def test_registration(self):
        response = self.client.post(reverse('users:register'), {
            'email': 'new@example.com', 'name': 'Мария', 'surname': 'Петрова',
            'password1': 'Registration-Secret-42!', 'password2': 'Registration-Secret-42!',
            'is_staff': True, 'is_superuser': True,
        })
        self.assertRedirects(response, reverse('users:login'))
        user = User.objects.get(email='new@example.com')
        self.assertTrue(user.check_password('Registration-Secret-42!'))
        self.assertTrue(user.avatar.storage.exists(user.avatar.name))
        self.assertFalse(user.is_staff or user.is_superuser)
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_registration_followed_by_login(self):
        for index, password in enumerate(('Registration-Secret-42!', ' Secret-With-Spaces-42! ')):
            with self.subTest(index=index):
                self.client.logout()
                email = f'registration{index}@example.com'
                response = self.client.post(reverse('users:register'), {
                    'email': email, 'name': 'Мария', 'surname': 'Петрова',
                    'password1': password, 'password2': password,
                })
                self.assertRedirects(response, reverse('users:login'))
                user = User.objects.get(email=email)
                self.assertNotEqual(user.password, password)
                self.assertTrue(user.check_password(password))
                response = self.client.post(reverse('users:login'), {
                    'email': email, 'password': password,
                })
                self.assertRedirects(response, reverse('projects:project_list'))
                self.assertEqual(int(self.client.session['_auth_user_id']), user.pk)

    def test_registration_rejects_invalid_data(self):
        for changes, field in (
            ({'email': self.user.email}, 'email'),
            ({'password1': '123', 'password2': '123'}, 'password2'),
            ({'password2': 'Different-Secret-42!'}, 'password2'),
        ):
            with self.subTest(changes=changes):
                data = {
                    'email': 'new@example.com', 'name': 'Мария', 'surname': 'Петрова',
                    'password1': 'Registration-Secret-42!',
                    'password2': 'Registration-Secret-42!',
                }
                response = self.client.post(reverse('users:register'), {**data, **changes})
                self.assertIn(field, response.context['form'].errors)
                self.assertEqual(User.objects.count(), 2)

    def test_login_and_logout(self):
        url = reverse('users:login')
        response = self.client.post(url, {'email': self.user.email, 'password': 'wrong'})
        self.assertTrue(response.context['form'].non_field_errors())
        self.assertNotIn('_auth_user_id', self.client.session)
        response = self.client.post(url, {
            'email': self.user.email, 'password': 'Account-Secret-42!',
        })
        self.assertRedirects(response, reverse('projects:project_list'))
        self.assertEqual(int(self.client.session['_auth_user_id']), self.user.pk)
        self.assertEqual(self.client.get(reverse('users:logout')).status_code, 405)
        self.client.post(reverse('users:logout'))
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_public_profile_and_owner_controls(self):
        project = Project.objects.create(name='Мой проект', owner=self.user)
        Project.objects.create(name='Чужой проект', owner=self.other)
        response = self.client.get(self.profile_url)
        for value in ('Анна Смирнова', self.user.avatar.url, project.name, 'Навыки не указаны'):
            self.assertContains(response, value)
        self.assertNotContains(response, 'Чужой проект')
        self.assertNotContains(response, 'Добавить проект')
        self.client.force_login(self.user)
        self.assertContains(self.client.get(self.profile_url), 'id="add-skill-btn"')
        self.client.force_login(self.other)
        self.assertNotContains(self.client.get(self.profile_url), 'id="add-skill-btn"')
        self.assertEqual(self.client.get(
            reverse('users:user_detail', args=[999999])).status_code, 404)

    def test_profile_edit(self):
        self.client.force_login(self.user)
        url = reverse('users:edit_profile')
        self.assertEqual(self.client.get(url).context['form'].instance, self.user)
        response = self.client.post(url, {
            'name': 'Анна', 'surname': 'Новая', 'about': 'Изучаю Django',
            'phone': '89990000000', 'github_url': 'https://github.com/example',
            'user_id': self.other.pk, 'is_staff': True,
        })
        self.assertRedirects(response, self.profile_url)
        self.user.refresh_from_db()
        self.assertEqual((self.user.surname, self.user.phone), ('Новая', '+79990000000'))
        self.assertTrue(self.user.check_password('Account-Secret-42!'))
        self.assertFalse(self.user.is_staff)
        self.assertEqual(self.user.avatar.name, 'avatars/a.png')
        self.other.refresh_from_db()
        self.assertEqual(self.other.surname, 'Иванов')

    def test_profile_validation(self):
        self.client.force_login(self.user)
        for field, value in (
            ('phone', '123'), ('phone', '+79991234567'),
            ('github_url', 'https://github.com.example.com'),
        ):
            with self.subTest(field=field, value=value):
                response = self.client.post(reverse('users:edit_profile'), {
                    'name': 'Не сохранится', 'surname': 'Тест', field: value,
                })
                self.assertIn(field, response.context['form'].errors)
                self.user.refresh_from_db()
                self.assertEqual(self.user.name, 'Анна')

    def test_avatar_upload(self):
        self.client.force_login(self.user)
        image = BytesIO()
        Image.new('RGB', (10, 10)).save(image, format='PNG')
        upload = SimpleUploadedFile('new.png', image.getvalue(), content_type='image/png')
        response = self.client.post(reverse('users:edit_profile'), {
            'name': 'Анна', 'surname': 'Смирнова', 'avatar': upload,
        })
        self.assertRedirects(response, self.profile_url)
        self.user.refresh_from_db()
        self.assertTrue(self.user.avatar.storage.exists(self.user.avatar.name))
        self.assertNotEqual(self.user.avatar.name, 'avatars/a.png')

    def test_password_change(self):
        self.client.force_login(self.user)
        response = self.client.post(reverse('users:change_password'), {
            'old_password': 'Account-Secret-42!',
            'new_password1': 'Changed-Secret-93!', 'new_password2': 'Changed-Secret-93!',
        })
        self.assertRedirects(response, self.profile_url)
        self.user.refresh_from_db()
        self.assertFalse(self.user.check_password('Account-Secret-42!'))
        self.assertTrue(self.user.check_password('Changed-Secret-93!'))
        self.assertEqual(int(self.client.session['_auth_user_id']), self.user.pk)

    def test_password_errors(self):
        self.client.force_login(self.user)
        for changes, field in (
            ({'old_password': 'wrong'}, 'old_password'),
            ({'new_password2': 'Different-42!'}, 'new_password2'),
            ({'new_password1': '123', 'new_password2': '123'}, 'new_password2'),
        ):
            with self.subTest(changes=changes):
                data = dict(old_password='Account-Secret-42!',
                            new_password1='Changed-Secret-93!', new_password2='Changed-Secret-93!')
                response = self.client.post(reverse('users:change_password'), {**data, **changes})
                self.assertIn(field, response.context['form'].errors)
                self.user.refresh_from_db()
                self.assertTrue(self.user.check_password('Account-Secret-42!'))

    def test_anonymous_profile_forms(self):
        for route in ('users:edit_profile', 'users:change_password'):
            for method in (self.client.get, self.client.post):
                with self.subTest(route=route, method=method.__name__):
                    url = reverse(route)
                    self.assertRedirects(method(url), f'{reverse("users:login")}?next={url}')

    def test_skill_add_reuse_and_remove(self):
        self.client.force_login(self.user)
        response = self.client.post(
            self.add_url, {'name': ' Python '}, content_type='application/json')
        self.assertEqual(response.json(), {
                         'skill_id': self.skill.pk, 'created': False, 'added': True})
        response = self.client.post(self.add_url, {'skill_id': self.skill.pk},
                                    content_type='application/json')
        self.assertFalse(response.json()['added'])
        self.other.skills.add(self.skill)
        self.assertEqual(self.client.post(self.remove_url).json(), {'removed': True})
        self.assertFalse(self.user.skills.exists())
        self.assertTrue(self.other.skills.filter(pk=self.skill.pk).exists())
        response = self.client.post(
            self.add_url, {'name': 'Django'}, content_type='application/json')
        self.assertTrue(response.json()['created'])
        self.assertTrue(self.user.skills.filter(name='Django').exists())

    def test_skill_permissions_and_validation(self):
        for user in (None, self.other):
            if user:
                self.client.force_login(user)
            for url in (self.add_url, self.remove_url):
                with self.subTest(user=user, url=url):
                    self.assertEqual(self.client.post(url, {}).status_code, 403)
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(self.add_url).status_code, 405)
        for data in ({'name': ''}, {'name': 'x' * 125}, {'skill_id': 'bad'}):
            response = self.client.post(self.add_url, data, content_type='application/json')
            self.assertEqual(response.status_code, 400)
        self.assertFalse(self.user.skills.exists())

    def test_skill_autocomplete(self):
        for number in range(12):
            Skill.objects.create(name=f'Py{number:02}')
        response = self.client.get(reverse('users:skill_list'), {'q': 'py'})
        self.assertEqual([item['name'] for item in response.json()],
                         [f'Py{i:02}' for i in range(10)])
        self.assertEqual(self.client.get(reverse('users:skill_list'), {'q': 'unknown'}).json(), [])

    def test_participant_sort_filter_and_pagination(self):
        members = [
            User.objects.create_user(
                email=f'p{i}@example.com', name=f'Участник {i}',
                surname='Тест', avatar='avatars/a.png',
            )
            for i in range(13)
        ]
        skill = Skill.objects.create(name='C++ & веб')
        for member in members:
            member.skills.add(skill)
        url = reverse('users:user_list')
        response = self.client.get(url)
        self.assertEqual(list(response.context['page_obj']), members[::-1][:12])
        response = self.client.get(url, {'skill': skill.name})
        self.assertEqual(response.context['page_obj'].paginator.count, 13)
        self.assertContains(response, f'?{urlencode({"skill": skill.name})}&amp;page=2')
        response = self.client.get(url, {'skill': skill.name, 'page': 2})
        self.assertEqual(list(response.context['page_obj']), members[:1])
        self.assertEqual(self.client.get(
            url, {'skill': 'Unknown'}).context['page_obj'].paginator.count, 0)

    def test_csrf_protection(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.user)
        for url in (self.add_url, self.remove_url, reverse('users:logout'),
                    reverse('users:edit_profile'), reverse('users:change_password')):
            with self.subTest(url=url):
                self.assertEqual(client.post(url, {}).status_code, 403)
        self.assertFalse(self.user.skills.exists())

    def test_administration(self):
        for model in (User, Skill):
            self.assertTrue(admin.site.is_registered(model))
        url = reverse('admin:users_user_changelist')
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(url).status_code, 302)
        self.user.is_staff = True
        self.user.save()
        self.assertEqual(self.client.get(url).status_code, 403)
        self.user.is_superuser = True
        self.user.save()
        self.assertEqual(self.client.get(url).status_code, 200)
        response = self.client.post(reverse('admin:users_user_add'), {
            'email': 'admin-added@example.com', 'name': 'Новый', 'surname': 'Участник',
            'password1': 'Admin-added-42!', 'password2': 'Admin-added-42!',
        })
        self.assertEqual(response.status_code, 302)
        self.assertTrue(User.objects.get(
            email='admin-added@example.com').check_password('Admin-added-42!'))


class SeedDataTests(TestCase):
    def setUp(self):
        media_root = self.enterContext(TemporaryDirectory())
        self.enterContext(self.settings(MEDIA_ROOT=media_root))
        self.enterContext(patch.dict(os.environ, {'DEMO_PASSWORD': 'Demo-Secret-42!'}))
        self.output = StringIO()

    def test_seed_and_repeat(self):
        call_command('seed_data', stdout=self.output)
        self.assertEqual((User.objects.count(), Skill.objects.count(),
                         Project.objects.count()), (5, 10, 5))
        for user in User.objects.all():
            self.assertTrue(user.is_active and user.check_password('Demo-Secret-42!'))
            self.assertFalse(user.is_staff or user.is_superuser)
            self.assertTrue(user.skills.exists())
            self.assertTrue(user.avatar.storage.exists(user.avatar.name))
            self.assertTrue(user.owned_projects.get().participants.filter(pk=user.pk).exists())
        self.assertEqual(Project.objects.filter(status='open').count(), 3)
        passwords = list(User.objects.order_by('pk').values_list('password', flat=True))
        with patch.dict(os.environ, {'DEMO_PASSWORD': 'Different-Secret-42!'}):
            call_command('seed_data', stdout=self.output)
        self.assertEqual((User.objects.count(), Skill.objects.count(),
                         Project.objects.count()), (5, 10, 5))
        self.assertEqual(list(User.objects.order_by(
            'pk').values_list('password', flat=True)), passwords)
        self.assertNotIn('Demo-Secret-42!', self.output.getvalue())

    def test_seed_preserves_existing_user_and_requires_password(self):
        user = User.objects.create_user(email='anna@example.com',
                                        name='Другой', avatar='avatars/a.png')
        project = Project.objects.create(name='Личный проект', owner=user)
        with patch.dict(os.environ, {'DEMO_PASSWORD': ''}):
            with self.assertRaisesMessage(CommandError, 'DEMO_PASSWORD'):
                call_command('seed_data', stdout=self.output)
        self.assertEqual(User.objects.count(), 1)
        call_command('seed_data', stdout=self.output)
        user.refresh_from_db()
        self.assertEqual(user.name, 'Другой')
        self.assertQuerySetEqual(user.owned_projects.all(), [project])
        self.assertFalse(user.skills.exists())
