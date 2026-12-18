from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from scheduling import swaps
from scheduling.models import DayOff, Notification, ShiftSwap, WorkShift

from .helpers import PASSWORD, ROME, make_company, make_shift, make_staff

User = get_user_model()


def at(days, hour):
    day = timezone.localdate(timezone=ROME) + timedelta(days=days)
    from datetime import datetime
    return datetime(day.year, day.month, day.day, hour, tzinfo=ROME)


class Base(TestCase):
    def account(self, person, email):
        user = User.objects.create_user(
            email=email, password=PASSWORD, is_active=True)
        person.user = user
        person.save()
        return user

    def setUp(self):
        self.owner, self.company = make_company()
        self.anna = make_staff(self.company, "Anna", weekly_hours=40)
        self.luca = make_staff(self.company, "Luca", weekly_hours=40)
        self.anna_user = self.account(self.anna, "anna@example.com")
        self.luca_user = self.account(self.luca, "luca@example.com")
        self.s_anna = make_shift(
            self.company, self.anna, at(5, 9), at(5, 17))
        self.s_luca = make_shift(
            self.company, self.luca, at(6, 14), at(6, 22))

    def propose(self, kind="give", **extra):
        return swaps.create(
            self.company, self.anna, self.luca, kind, self.s_anna,
            self.s_luca if kind == "swap" else None, **extra)


class FlowTests(Base):
    def test_give_full_flow(self):
        swap = self.propose()
        self.assertEqual(swap.status, ShiftSwap.WAITING_COLLEAGUE)
        self.assertTrue(Notification.objects.filter(
            user=self.luca_user, title__contains="Anna").exists())

        swaps.respond(swap, self.luca, True)
        swap.refresh_from_db()
        self.assertEqual(swap.status, ShiftSwap.WAITING_OWNER)
        self.assertTrue(Notification.objects.filter(
            user=self.owner, title__contains="approvare").exists())
        # finche' il titolare non approva, il turno resta di Anna
        self.s_anna.refresh_from_db()
        self.assertEqual(self.s_anna.staff, self.anna)

        swaps.approve(swap)
        self.s_anna.refresh_from_db()
        self.assertEqual(self.s_anna.staff, self.luca)
        self.assertEqual(
            Notification.objects.filter(
                title="Scambio turno approvato").count(), 2)

    def test_swap_exchanges_both_shifts(self):
        swap = self.propose("swap")
        swaps.respond(swap, self.luca, True)
        swaps.approve(swap)
        self.s_anna.refresh_from_db()
        self.s_luca.refresh_from_db()
        self.assertEqual(self.s_anna.staff, self.luca)
        self.assertEqual(self.s_luca.staff, self.anna)

    def test_colleague_can_decline_and_requester_can_cancel(self):
        swap = self.propose()
        swaps.respond(swap, self.luca, False)
        swap.refresh_from_db()
        self.assertEqual(swap.status, ShiftSwap.DECLINED)
        self.assertTrue(Notification.objects.filter(
            user=self.anna_user, title__contains="rifiutato").exists())

        again = self.propose()
        swaps.cancel(again, self.anna)
        again.refresh_from_db()
        self.assertEqual(again.status, ShiftSwap.CANCELLED)

    def test_owner_reject_leaves_shifts(self):
        swap = self.propose()
        swaps.respond(swap, self.luca, True)
        swaps.reject(swap, "serve Anna")
        self.s_anna.refresh_from_db()
        self.assertEqual(self.s_anna.staff, self.anna)
        swap.refresh_from_db()
        self.assertEqual(swap.status, ShiftSwap.REJECTED)


class RuleTests(Base):
    def test_cannot_offer_someone_elses_or_past_shift(self):
        with self.assertRaises(swaps.SwapError):
            swaps.create(self.company, self.anna, self.luca, "give",
                         self.s_luca)
        past = make_shift(self.company, self.anna, at(-3, 9), at(-3, 12))
        with self.assertRaises(swaps.SwapError):
            swaps.create(self.company, self.anna, self.luca, "give", past)

    def test_swap_needs_a_colleague_shift_of_the_colleague(self):
        with self.assertRaises(swaps.SwapError):
            swaps.create(self.company, self.anna, self.luca, "swap",
                         self.s_anna, None)
        with self.assertRaises(swaps.SwapError):
            swaps.create(self.company, self.anna, self.luca, "swap",
                         self.s_anna, self.s_anna)

    def test_colleague_without_account_or_other_company(self):
        sara = make_staff(self.company, "Sara")
        with self.assertRaises(swaps.SwapError):
            swaps.create(self.company, self.anna, sara, "give",
                         self.s_anna)
        _, other = make_company("b@example.com", "B")
        bob = make_staff(other, "Bob")
        with self.assertRaises(swaps.SwapError):
            swaps.create(self.company, self.anna, bob, "give", self.s_anna)

    def test_one_open_proposal_per_shift(self):
        self.propose()
        with self.assertRaises(swaps.SwapError):
            self.propose()

    def test_only_the_colleague_answers(self):
        swap = self.propose()
        with self.assertRaises(swaps.SwapError):
            swaps.respond(swap, self.anna, True)

    def test_approve_fails_if_shift_changed_or_overlaps(self):
        swap = self.propose()
        swaps.respond(swap, self.luca, True)
        # Luca nel frattempo ha un turno che si sovrappone a quello di Anna
        make_shift(self.company, self.luca, at(5, 12), at(5, 20))
        with self.assertRaises(swaps.SwapError):
            swaps.approve(swap)
        self.s_anna.refresh_from_db()
        self.assertEqual(self.s_anna.staff, self.anna)
        swap.refresh_from_db()
        self.assertEqual(swap.status, ShiftSwap.WAITING_OWNER)

    def test_approve_fails_if_colleague_is_off(self):
        swap = self.propose()
        swaps.respond(swap, self.luca, True)
        from scheduling import services
        day = services.business_day(self.s_anna.start_at, ROME)
        DayOff.objects.create(
            company=self.company, staff=self.luca, date=day)
        with self.assertRaises(swaps.SwapError):
            swaps.approve(swap)
        self.assertEqual(WorkShift.objects.get(
            pk=self.s_anna.pk).staff, self.anna)

    def test_swap_of_overlapping_times_is_possible(self):
        # Turni sovrapposti nel tempo: dopo lo scambio ognuno ha il suo.
        other = make_shift(self.company, self.luca, at(5, 12), at(5, 20))
        swap = swaps.create(self.company, self.anna, self.luca, "swap",
                            self.s_anna, other)
        swaps.respond(swap, self.luca, True)
        swaps.approve(swap)
        self.s_anna.refresh_from_db()
        self.assertEqual(self.s_anna.staff, self.luca)

    def test_warning_when_colleague_has_no_contract(self):
        sara = make_staff(self.company, "Sara")
        self.account(sara, "sara@example.com")
        swap = swaps.create(self.company, self.anna, sara, "give",
                            self.s_anna)
        self.assertTrue(any("Sara" in w for w in swaps.warnings(swap)))


class ViewTests(Base):
    def test_staff_pages_and_actions(self):
        self.client.force_login(self.anna_user)
        page = self.client.get(
            reverse("scheduling:my-swap-new") + f"?shift={self.s_anna.pk}")
        self.assertContains(page, "Luca")
        response = self.client.post(reverse("scheduling:my-swap-new"), {
            "kind": "give", "shift": self.s_anna.pk,
            "colleague": self.luca.pk, "message": "visita medica"})
        self.assertRedirects(response, reverse("scheduling:my-swaps"))
        swap = ShiftSwap.objects.get()

        # chi ha proposto non puo' accettare al posto del collega
        self.client.post(
            reverse("scheduling:my-swap-respond", args=[swap.pk]),
            {"action": "accept"})
        swap.refresh_from_db()
        self.assertEqual(swap.status, ShiftSwap.WAITING_COLLEAGUE)

        self.client.force_login(self.luca_user)
        page = self.client.get(reverse("scheduling:my-swaps"))
        self.assertContains(page, "visita medica")
        self.client.post(
            reverse("scheduling:my-swap-respond", args=[swap.pk]),
            {"action": "accept"})
        swap.refresh_from_db()
        self.assertEqual(swap.status, ShiftSwap.WAITING_OWNER)

        # i dipendenti non approvano
        self.client.post(
            reverse("scheduling:swap-decide", args=[swap.pk]),
            {"action": "approve"})
        swap.refresh_from_db()
        self.assertEqual(swap.status, ShiftSwap.WAITING_OWNER)

        self.client.force_login(self.owner)
        page = self.client.get(reverse("scheduling:swaps"))
        self.assertContains(page, "Anna")
        self.client.post(
            reverse("scheduling:swap-decide", args=[swap.pk]),
            {"action": "approve", "note": "ok"})
        swap.refresh_from_db()
        self.assertEqual(swap.status, ShiftSwap.APPROVED)
        self.s_anna.refresh_from_db()
        self.assertEqual(self.s_anna.staff, self.luca)

    def test_swap_form_requires_colleague_shift_for_swap(self):
        self.client.force_login(self.anna_user)
        page = self.client.post(reverse("scheduling:my-swap-new"), {
            "kind": "swap", "shift": self.s_anna.pk,
            "colleague": self.luca.pk})
        self.assertEqual(page.status_code, 200)
        self.assertFalse(ShiftSwap.objects.exists())

    def test_other_company_cannot_act(self):
        swap = self.propose()
        owner_b, _ = make_company("b@example.com", "B")
        self.client.force_login(owner_b)
        response = self.client.post(
            reverse("scheduling:swap-decide", args=[swap.pk]),
            {"action": "approve"})
        self.assertEqual(response.status_code, 404)
        swap.refresh_from_db()
        self.assertEqual(swap.status, ShiftSwap.WAITING_COLLEAGUE)

    def test_menu_badges(self):
        swap = self.propose()
        self.client.force_login(self.luca_user)
        page = self.client.get(reverse("scheduling:me"))
        self.assertContains(page, "Scambi")
        swaps.respond(swap, self.luca, True)
        self.client.force_login(self.owner)
        page = self.client.get(reverse("scheduling:requests"))
        self.assertContains(page, "Scambi turno")
