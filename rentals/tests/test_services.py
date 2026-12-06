"""Hires, payments and vehicle availability through the service layer."""
from datetime import timedelta
from unittest import skipUnless

from django.core.exceptions import PermissionDenied
from django.db import DatabaseError, IntegrityError, connection, transaction
from django.test import TestCase
from django.utils import timezone

from core.models import AppendOnlyError
from core.testing import RATE, make_client, make_hire, make_owner, make_staff, make_vehicle, pay
from rentals import services
from rentals.models import Hire, Payment, Vehicle, VehicleRate, VehicleStatus
from rentals.services import BusinessRuleError


class Base(TestCase):
    def setUp(self):
        self.owner = make_owner(phone="+254711000001")
        self.staff = make_staff()
        self.client_rec = make_client(self.staff)


class VehicleAvailabilityTests(Base):
    def test_new_vehicle_starts_available(self):
        v = make_vehicle(self.owner)
        self.assertEqual(v.status, VehicleStatus.AVAILABLE)

    def test_new_vehicle_cannot_start_on_hire(self):
        with self.assertRaises(BusinessRuleError):
            services.save_vehicle(self.owner, Vehicle(plate="KDD 1D", make="X", model="Y", status=VehicleStatus.ON_HIRE))

    def test_staff_cannot_add_vehicles_or_set_rates(self):
        with self.assertRaises(PermissionDenied):
            services.save_vehicle(self.staff, Vehicle(plate="KDD 2D", make="X", model="Y"))
        v = make_vehicle(self.owner)
        with self.assertRaises(PermissionDenied):
            services.set_rate(self.staff, v, 100)

    def test_hire_marks_on_hire_and_return_frees_it(self):
        v = make_vehicle(self.owner)
        h = make_hire(self.staff, v, self.client_rec, hours_ago=3)
        v.refresh_from_db()
        self.assertEqual(v.status, VehicleStatus.ON_HIRE)
        services.close_hire(self.staff, h, timezone.now())
        v.refresh_from_db()
        self.assertEqual(v.status, VehicleStatus.AVAILABLE)

    def test_vehicle_in_maintenance_cannot_be_hired(self):
        v = make_vehicle(self.owner)
        v.status = VehicleStatus.MAINTENANCE
        services.save_vehicle(self.owner, v)
        with self.assertRaisesMessage(BusinessRuleError, "not available"):
            make_hire(self.staff, v, self.client_rec)

    def test_status_cannot_leave_on_hire_while_hire_is_open(self):
        v = make_vehicle(self.owner)
        make_hire(self.staff, v, self.client_rec)
        v.refresh_from_db()
        v.status = VehicleStatus.AVAILABLE
        with self.assertRaises(BusinessRuleError):
            services.save_vehicle(self.owner, v)

    def test_cannot_set_on_hire_by_hand(self):
        v = make_vehicle(self.owner)
        v.status = VehicleStatus.ON_HIRE
        with self.assertRaises(BusinessRuleError):
            services.save_vehicle(self.owner, v)


class HireTests(Base):
    def test_rate_is_copied_from_vehicle(self):
        v = make_vehicle(self.owner)
        h = make_hire(self.staff, v, self.client_rec)
        self.assertEqual(h.daily_rate_minor, RATE)

    def test_later_rate_change_does_not_alter_existing_hire(self):
        v = make_vehicle(self.owner)
        h = make_hire(self.staff, v, self.client_rec)
        services.set_rate(self.owner, v, 999_900)
        h.refresh_from_db()
        self.assertEqual(h.daily_rate_minor, RATE)
        self.assertEqual(v.current_rate_minor(), 999_900)

    def test_vehicle_without_rate_cannot_be_hired(self):
        v = make_vehicle(self.owner, rate=None)
        with self.assertRaisesMessage(BusinessRuleError, "no daily rate"):
            make_hire(self.staff, v, self.client_rec)

    def test_one_open_hire_per_vehicle(self):
        v = make_vehicle(self.owner)
        make_hire(self.staff, v, self.client_rec)
        with self.assertRaises(BusinessRuleError):
            make_hire(self.staff, v, self.client_rec)

    def test_database_blocks_second_open_hire(self):
        v = make_vehicle(self.owner)
        h = make_hire(self.staff, v, self.client_rec)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Hire.objects.create(vehicle=v, client=self.client_rec, start_at=h.start_at, daily_rate_minor=1)

    def test_start_cannot_be_in_the_future(self):
        v = make_vehicle(self.owner)
        with self.assertRaisesMessage(BusinessRuleError, "future"):
            services.create_hire(self.staff, vehicle=v, client=self.client_rec, start_at=timezone.now() + timedelta(hours=1))

    def test_return_days_and_errors(self):
        v = make_vehicle(self.owner)
        h = make_hire(self.staff, v, self.client_rec, hours_ago=30)
        with self.assertRaisesMessage(BusinessRuleError, "after the start"):
            services.close_hire(self.staff, h, h.start_at - timedelta(minutes=1))
        h = services.close_hire(self.staff, h, h.start_at + timedelta(hours=25, minutes=59))
        self.assertEqual(h.days_charged, 1)
        with self.assertRaisesMessage(BusinessRuleError, "already closed"):
            services.close_hire(self.staff, h, timezone.now())

    def test_return_at_26_hours_costs_a_second_day(self):
        v = make_vehicle(self.owner)
        h = make_hire(self.staff, v, self.client_rec, hours_ago=30)
        h = services.close_hire(self.staff, h, h.start_at + timedelta(hours=26))
        self.assertEqual(h.days_charged, 2)

    def test_states_through_the_service_layer(self):
        cases = [(23, RATE, "active"), (25, RATE, "due_back"), (27, RATE, "overdue"), (47, 2 * RATE, "active"), (1, 0, "due_back")]
        for hours_ago, paid, state in cases:
            with self.subTest(hours_ago=hours_ago, paid=paid):
                h = make_hire(self.staff, make_vehicle(self.owner), self.client_rec, hours_ago=hours_ago)
                if paid:
                    pay(self.staff, h, paid)
                self.assertEqual(services.summarise_hire(h).state, state)

    def test_settle_is_owner_only_and_needs_return(self):
        v = make_vehicle(self.owner)
        h = make_hire(self.staff, v, self.client_rec, hours_ago=5)
        with self.assertRaisesMessage(BusinessRuleError, "must be returned"):
            services.settle_hire(self.owner, h, "Paid")
        services.close_hire(self.staff, h, timezone.now())
        with self.assertRaises(PermissionDenied):
            services.settle_hire(self.staff, h, "Paid")
        with self.assertRaisesMessage(BusinessRuleError, "note is required"):
            services.settle_hire(self.owner, h, "  ")
        h = services.settle_hire(self.owner, h, "Paid in full")
        self.assertIsNotNone(h.settled_at)

    def test_cancel_hire(self):
        v = make_vehicle(self.owner)
        h = make_hire(self.staff, v, self.client_rec)
        with self.assertRaises(PermissionDenied):
            services.cancel_hire(self.staff, h, "mistake")
        with self.assertRaisesMessage(BusinessRuleError, "reason"):
            services.cancel_hire(self.owner, h, "")
        h = services.cancel_hire(self.owner, h, "Started by mistake")
        v.refresh_from_db()
        self.assertEqual(v.status, VehicleStatus.AVAILABLE)
        self.assertEqual(services.summarise_hire(h).state, "cancelled")
        self.assertFalse(Hire.objects.open().filter(pk=h.pk).exists())
        # The vehicle can be hired again straight away.
        make_hire(self.staff, v, self.client_rec)
        with self.assertRaisesMessage(BusinessRuleError, "Only an open hire"):
            services.cancel_hire(self.owner, h, "again")

    def test_cancel_refused_with_money_on_the_hire(self):
        h = make_hire(self.staff, make_vehicle(self.owner), self.client_rec)
        p = pay(self.staff, h, RATE)
        with self.assertRaisesMessage(BusinessRuleError, "has payments"):
            services.cancel_hire(self.owner, h, "mistake")
        services.reverse_payment(self.owner, p, "wrong hire")
        services.cancel_hire(self.owner, h, "mistake")
        with self.assertRaisesMessage(BusinessRuleError, "cancelled"):
            pay(self.staff, h, RATE)


class PaymentTests(Base):
    def setUp(self):
        super().setUp()
        self.hire = make_hire(self.staff, make_vehicle(self.owner), self.client_rec)

    def test_credit_carries_forward(self):
        pay(self.staff, self.hire, 600_000)
        s = services.summarise_hire(self.hire)
        self.assertEqual((s.paid_days, s.credit_minor), (1, 200_000))
        pay(self.staff, self.hire, 200_000)
        s = services.summarise_hire(self.hire)
        self.assertEqual((s.paid_days, s.credit_minor), (2, 0))

    def test_balance_at_return_owed_and_refundable(self):
        h1 = make_hire(self.staff, make_vehicle(self.owner), self.client_rec, hours_ago=30)
        pay(self.staff, h1, RATE)
        h1 = services.close_hire(self.staff, h1, timezone.now())
        self.assertEqual(services.summarise_hire(h1).balance_minor, RATE)
        h2 = make_hire(self.staff, make_vehicle(self.owner), self.client_rec, hours_ago=10)
        pay(self.staff, h2, 3 * RATE)
        h2 = services.close_hire(self.staff, h2, timezone.now())
        self.assertEqual(services.summarise_hire(h2).balance_minor, -2 * RATE)

    def test_reference_normalised_and_duplicates_blocked(self):
        p = pay(self.staff, self.hire, 100, reference=" qgh7k2lm9p ")
        self.assertEqual(p.reference, "QGH7K2LM9P")
        with self.assertRaisesMessage(BusinessRuleError, "already been logged"):
            pay(self.staff, self.hire, 100, reference="QGH7K2LM9P")

    def test_mpesa_format_but_bank_free_form(self):
        with self.assertRaisesMessage(BusinessRuleError, "M-Pesa codes"):
            pay(self.staff, self.hire, 100, reference="ABC")
        pay(self.staff, self.hire, 100, method="bank_transfer", reference="FT-2026-001")

    def test_database_checks_mpesa_format(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Payment.objects.create(hire=self.hire, amount_minor=100, method="mpesa", reference="ABC")

    def test_amount_and_future_date(self):
        with self.assertRaises(BusinessRuleError):
            pay(self.staff, self.hire, 0)
        with self.assertRaisesMessage(BusinessRuleError, "future"):
            pay(self.staff, self.hire, 100, received_at=timezone.now() + timedelta(hours=1))

    def test_payments_are_append_only_in_the_app(self):
        p = pay(self.staff, self.hire, 100)
        p.amount_minor = 1
        with self.assertRaises(AppendOnlyError):
            p.save()
        with self.assertRaises(AppendOnlyError):
            p.delete()
        with self.assertRaises(AppendOnlyError):
            Payment.objects.filter(pk=p.pk).update(amount_minor=1)
        with self.assertRaises(AppendOnlyError):
            Payment.objects.filter(pk=p.pk).delete()

    @skipUnless(connection.vendor == "postgresql", "PostgreSQL trigger")
    def test_payments_are_append_only_in_the_database(self):
        p = pay(self.staff, self.hire, 100)
        for sql in ("update payments set amount_minor = 1 where id = %s", "delete from payments where id = %s"):
            with self.subTest(sql=sql), self.assertRaisesMessage(DatabaseError, "cannot be changed"):
                with transaction.atomic(), connection.cursor() as cur:
                    cur.execute(sql, [p.pk])

    @skipUnless(connection.vendor == "postgresql", "PostgreSQL trigger")
    def test_hire_terms_are_fixed_in_the_database(self):
        with self.assertRaisesMessage(DatabaseError, "cannot be changed"):
            with transaction.atomic(), connection.cursor() as cur:
                cur.execute("update hires set daily_rate_minor = 1 where id = %s", [self.hire.pk])

    def test_reversal_owner_only_once_with_reason(self):
        p = pay(self.staff, self.hire, RATE)
        with self.assertRaises(PermissionDenied):
            services.reverse_payment(self.staff, p, "typo")
        with self.assertRaisesMessage(BusinessRuleError, "reason"):
            services.reverse_payment(self.owner, p, " ")
        r = services.reverse_payment(self.owner, p, "Wrong hire")
        self.assertEqual(r.amount_minor, -RATE)
        with self.assertRaisesMessage(BusinessRuleError, "already been reversed"):
            services.reverse_payment(self.owner, p, "again")
        with self.assertRaisesMessage(BusinessRuleError, "cannot be reversed"):
            services.reverse_payment(self.owner, r, "again")
        self.assertEqual(services.summarise_hire(self.hire).total_paid_minor, 0)

    def test_rate_history_kept(self):
        v = self.hire.vehicle
        services.set_rate(self.owner, v, 500_000)
        self.assertEqual(VehicleRate.objects.filter(vehicle=v).count(), 2)
