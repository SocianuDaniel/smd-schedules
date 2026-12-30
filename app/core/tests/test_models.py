"""
Test for models.
"""
from django.test import TestCase
from django.contrib.auth import get_user_model

# from django.db.utils import IntegrityError


class ModelTest(TestCase):
    """Test models"""

    def test_create_user_with_email_successful(self):
        email = 'test@example.com'
        password = 'testpass123'
        user = get_user_model().objects.create_user(
            email=email,
            password=password
        )

        self.assertEqual(user.email, email)
        self.assertTrue(user.check_password(password))

    def test_user_has_normalise_email(self):
        email_checks = [
            ['test@EXAMPLE.com', 'test@example.com'],
            ['test1@example.COM', 'test1@example.com'],
            ['test2@EXAMPLE.COM', 'test2@example.com'],
            ['Test3@Example.Com', 'Test3@example.com']
        ]
        for email, expect in email_checks:
            user = get_user_model().objects.create_user(
                email=email,
                password="pass123"
                )
            self.assertEqual(user.email, expect)

    def test_input_email_is_empty(self):
        with self.assertRaises(ValueError):
            get_user_model().objects.create_user(
                email='',
                password="pass123"
            )

    def test_create_superuser(self):
        user = get_user_model().objects.create_superuser(
            email="test123@email.com",
            password="pass123"
        )
        self.assertTrue(user.is_superuser)
        self.assertTrue(user.is_staff)

# ------------- tests for daily shift --------------------------------------


class DisplayNameTests(TestCase):
    def make(self, **kw):
        return get_user_model().objects.create_user(
            email="x@example.com", password="pass12345", **kw)

    def test_company_name_comes_first(self):
        user = self.make(company_name="Bar Roma", first_name="Mario",
                         last_name="Rossi")
        self.assertEqual(user.display_name, "Bar Roma")

    def test_private_person_shows_first_and_last_name(self):
        user = self.make(first_name="Mario", last_name="Rossi")
        self.assertEqual(user.display_name, "Mario Rossi")

    def test_only_first_name_is_enough(self):
        self.assertEqual(self.make(first_name="Mario").display_name, "Mario")

    def test_blank_spaces_do_not_count(self):
        user = self.make(company_name="  ", first_name=" ", last_name="")
        self.assertEqual(user.display_name, "x@example.com")

    def test_email_only_when_nothing_else_is_filled(self):
        user = self.make()
        self.assertEqual(user.display_name, "x@example.com")
        self.assertEqual(user.get_full_name(), "x@example.com")
