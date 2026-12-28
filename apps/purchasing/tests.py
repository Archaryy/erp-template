from datetime import timedelta
from decimal import Decimal
from io import StringIO

from django.contrib.auth.models import Group, Permission, User
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.core.models import AuditLog, Notification
from apps.sales.models import Product
from apps.stock.levels import level_of
from apps.stock.models import StockMovement
from apps.stock.services import count_stock, move_stock, start_counting

from .models import PurchaseLine, PurchaseOrder, Receipt, ReceiptLine, Supplier
from .services import PurchaseRefused, close_order, place_order, receive_goods, undo_receipt

VIEW = ["view_supplier", "view_purchaseorder", "view_receipt"]
ORDER = VIEW + ["add_supplier", "change_supplier", "add_purchaseorder", "change_purchaseorder"]
RECEIVE = VIEW + ["add_receipt"]


class PurchasingTestCase(TestCase):
    def make_user(self, username, keys):
        user = User.objects.create_user(username, password="x")
        user.user_permissions.set(Permission.objects.filter(content_type__app_label="purchasing", codename__in=keys))
        return user

    def setUp(self):
        self.buyer = self.make_user("buyer", ORDER)
        self.staff = self.make_user("staff", RECEIVE)
        self.manager = self.make_user("manager", RECEIVE + ["undo_receipt"])
        self.supplier = Supplier.objects.create(name="Office Supply")
        self.chair = Product.objects.create(sku="CH", name="Chair", unit="pcs", unit_price=100)
        self.stock = start_counting(self.chair, opening=5)

    def draft(self):
        """10 chairs at 60 each (their stock is counted) and 1 assembly at 40 (not a product)."""
        order = PurchaseOrder.objects.create(supplier=self.supplier, created_by=self.buyer, tax_rate=10)
        self.chairs = PurchaseLine.objects.create(order=order, product=self.chair, description="Chair", quantity=10, unit_price=60)
        self.assembly = PurchaseLine.objects.create(order=order, description="Assembly", quantity=1, unit_price=40)
        return order

    def ordered(self):
        return place_order(self.draft())

    def receive(self, order, chairs=0, assembly=0, **details):
        return receive_goods(order, {self.chairs.pk: Decimal(chairs), self.assembly.pk: Decimal(assembly)}, received_by=self.staff, **details)

    def status(self, order):
        return PurchaseOrder.objects.get(pk=order.pk).status

    def refused(self, text):
        return self.assertRaisesMessage(PurchaseRefused, text)

    def post(self, name, record, **data):
        return self.client.post(reverse(f"purchasing:{name}", args=[record.pk]), data, follow=True)


class OrderingTests(PurchasingTestCase):
    def test_a_draft_becomes_an_order_once(self):
        order = self.draft()
        self.assertRegex(order.number, r"^PO-\d{4}-0001$")
        self.assertEqual((order.subtotal, order.tax_amount, order.total), (640, 64, 704))
        self.assertIsNone(order.order_date)
        order = place_order(order)
        self.assertEqual((order.status, order.order_date), ("ordered", timezone.localdate()))
        with self.refused("already ordered"):
            place_order(order)

    def test_what_cannot_be_ordered(self):
        with self.refused("at least one line"):
            place_order(PurchaseOrder.objects.create(supplier=self.supplier))
        order = self.draft()
        Supplier.objects.update(is_active=False)
        with self.refused("no longer in use"):
            place_order(order)


class ReceivingTests(PurchasingTestCase):
    """Received goods go into stock through the Stock module's own rules."""

    def test_part_first_and_then_the_rest(self):
        order = self.ordered()
        receipt = self.receive(order, chairs=4, reference="DN-7")
        self.assertEqual((self.status(order), level_of(self.stock)), ("partly_received", 9))
        entry = StockMovement.objects.first()
        self.assertEqual((entry.kind, entry.quantity, entry.document, entry.reference, entry.recorded_by),
                         ("in", 4, order.number, "DN-7", self.staff))
        self.assertEqual(receipt.lines.get().movement, entry)
        self.receive(order, chairs=6, assembly=1)
        self.assertEqual((self.status(order), level_of(self.stock)), ("received", 15))
        self.assertIsNone(ReceiptLine.objects.get(line=self.assembly).movement)  # nothing to put on a shelf
        with self.refused("is received"):
            self.receive(order, chairs=1)

    def test_never_more_than_ordered_and_nothing_half_saved(self):
        order = self.ordered()
        for chairs, assembly, text in ((11, 0, "only 10 still to come"), (3, 2, "only 1 still to come"), (0, 0, "Fill in"), (-1, 0, "less than zero")):
            with self.subTest(chairs=chairs, assembly=assembly), self.refused(text):
                self.receive(order, chairs=chairs, assembly=assembly)
        other = self.ordered()  # self.chairs is now a line of this one
        with self.refused("not on this order"):
            self.receive(order, chairs=1)
        self.assertEqual((Receipt.objects.count(), level_of(self.stock), self.status(other)), (0, 5, "ordered"))
        with self.assertRaises(IntegrityError), transaction.atomic():
            ReceiptLine.objects.create(receipt=Receipt.objects.create(order=other), line=self.chairs, quantity=0)

    def test_a_draft_or_cancelled_order_receives_nothing(self):
        order = self.draft()
        with self.refused("is draft"):
            self.receive(order, chairs=1)
        close_order(order, closed_by=self.buyer, reason="No")
        with self.refused("is cancelled"):
            self.receive(order, chairs=1)

    def test_the_buyer_hears_that_goods_arrived(self):
        order = self.ordered()
        self.receive(order, chairs=1)
        message = Notification.objects.get()
        self.assertEqual((message.recipient, message.text), (self.buyer, f"{order.number}: goods arrived from Office Supply."))


class UndoTests(PurchasingTestCase):
    """A delivery booked by mistake is undone on the order, and stock follows."""

    def test_undo_takes_the_goods_out_and_waits_for_them_again(self):
        order = self.ordered()
        receipt = self.receive(order, chairs=10, assembly=1)
        with self.refused("Say why the delivery"):
            undo_receipt(receipt, undone_by=self.manager, reason=" ")
        undo_receipt(receipt, undone_by=self.manager, reason="Wrong order")
        receipt.refresh_from_db()
        self.assertEqual((receipt.undone_by, receipt.undo_reason), (self.manager, "Wrong order"))
        self.assertEqual((self.status(order), level_of(self.stock)), ("ordered", 5))
        with self.refused("already been undone"):
            undo_receipt(receipt, undone_by=self.manager, reason="x")
        self.receive(order, chairs=10)
        self.assertEqual((self.status(order), level_of(self.stock)), ("partly_received", 15))

    def test_undo_is_refused_when_stock_says_no(self):
        order = self.ordered()
        receipt = self.receive(order, chairs=10)
        move_stock(self.stock, kind="out", quantity=Decimal("12"), recorded_by=self.staff)
        with self.refused("Chair: There are only 3 pcs"):
            undo_receipt(receipt, undone_by=self.manager, reason="x")
        count_stock(self.stock, counted=Decimal("20"), recorded_by=self.manager, reason="Found more")
        with self.refused("counted after"):
            undo_receipt(receipt, undone_by=self.manager, reason="x")
        self.assertEqual(self.status(order), "partly_received")

    def test_closing(self):
        order = self.ordered()
        with self.refused("Say why"):
            close_order(order, closed_by=self.buyer, reason="")
        receipt = self.receive(order, chairs=4)
        order = close_order(order, closed_by=self.buyer, reason="Sold out")
        self.assertEqual((order.status, order.closed_by, order.close_reason), ("closed", self.buyer, "Sold out"))
        self.assertEqual(level_of(self.stock), 9)  # what came stays
        with self.refused("is closed"):
            undo_receipt(receipt, undone_by=self.manager, reason="x")
        with self.refused("already closed"):
            close_order(order, closed_by=self.buyer, reason="x")
        self.assertEqual(close_order(self.ordered(), closed_by=self.buyer, reason="Too late").status, "cancelled")


class PurchasingPageTests(PurchasingTestCase):
    def form(self, *lines, **data):
        data = {"supplier": self.supplier.pk, "tax_rate": "0", "lines-TOTAL_FORMS": len(lines), "lines-INITIAL_FORMS": "0", **data}
        for i, line in enumerate(lines):
            data.update({f"lines-{i}-{field}": value for field, value in line.items()})
        return data

    def test_buyer_makes_and_places_an_order(self):
        self.client.force_login(self.buyer)
        url = reverse("purchasing:order_create")
        line = {"product": self.chair.pk, "quantity": "2"}
        self.assertContains(self.client.post(url, self.form(line)), "This field is required")  # the price is never guessed
        self.assertEqual(PurchaseOrder.objects.count(), 0)
        self.client.post(url, self.form({**line, "unit_price": "55"}))
        order = PurchaseOrder.objects.get()
        self.assertEqual((order.created_by, order.lines.get().description, order.total), (self.buyer, "Chair", 110))
        self.assertTrue(AuditLog.objects.filter(model_name="PurchaseOrder", action="created", user=self.buyer).exists())
        self.assertContains(self.post("order_place", order), "is now ordered")
        self.assertRedirects(self.client.get(reverse("purchasing:order_edit", args=[order.pk])), reverse("purchasing:order_detail", args=[order.pk]))
        self.client.post(reverse("purchasing:order_edit", args=[order.pk]), self.form({**line, "unit_price": "1"}))
        self.assertEqual(order.lines.count(), 1)
        self.assertEqual(self.post("order_receive", order, **{f"line_{order.lines.get().pk}": "2"}).status_code, 403)

    def test_staff_receive_and_only_managers_undo(self):
        order = self.ordered()
        self.client.force_login(self.staff)
        page = self.client.get(reverse("purchasing:order_detail", args=[order.pk]))
        self.assertContains(page, 'value="10"')  # filled in with what is still to come
        self.assertNotContains(page, "Cancel this order")
        boxes = {f"line_{self.chairs.pk}": "99", f"line_{self.assembly.pk}": ""}
        self.assertContains(self.post("order_receive", order, **boxes), "only 10 still to come")
        self.assertContains(self.post("order_receive", order, **{**boxes, f"line_{self.chairs.pk}": "3"}), "Goods received")
        receipt = Receipt.objects.get()
        self.assertEqual(self.post("receipt_undo", receipt, reason="x").status_code, 403)
        for name in ("order_place", "order_close"):
            self.assertEqual(self.post(name, order, reason="x").status_code, 403, name)
        self.assertEqual(self.client.get(reverse("purchasing:order_edit", args=[order.pk])).status_code, 403)
        self.client.force_login(self.manager)
        self.assertContains(self.post("receipt_undo", receipt, reason="Wrong box"), "Why: Wrong box")
        self.client.force_login(self.make_user("boss", ORDER + RECEIVE + ["undo_receipt"]))
        for name, record in (("order_place", order), ("order_receive", order), ("order_close", order), ("receipt_undo", receipt)):
            self.assertEqual(self.client.get(reverse(f"purchasing:{name}", args=[record.pk])).status_code, 405, name)

    def test_lists_filters_and_late_orders(self):
        self.client.force_login(self.buyer)
        late, draft = self.ordered(), self.draft()
        PurchaseOrder.objects.update(expected_date=timezone.localdate() - timedelta(days=1))
        on_time = self.ordered()
        PurchaseOrder.objects.filter(pk=on_time.pk).update(expected_date=timezone.localdate())
        url = reverse("purchasing:order_list")
        for query, found in (({"status": "late"}, [late]), ({"status": "draft"}, [draft]), ({"q": "office"}, [on_time, draft, late]), ({"q": "zzz"}, [])):
            self.assertEqual(list(self.client.get(url, query).context["orders"]), found, query)
        self.assertContains(self.client.get(url, {"export": "csv", "status": "late"}), late.number)
        self.assertEqual(self.client.get(reverse("core:dashboard")).context["purchasing_stats"], {"waiting": 2, "late": 1})
        self.client.post(reverse("purchasing:supplier_create"), {"name": "Roastery", "is_active": "on"})
        self.assertContains(self.client.get(reverse("purchasing:supplier_list"), {"q": "roast"}), "Roastery")


class SeededPurchasingTests(TestCase):
    def test_demo_orders_are_added_once(self):
        call_command("seed_demo", stdout=StringIO())
        orders = PurchaseOrder.objects.order_by("pk")
        self.assertEqual([(o.status, o.is_late) for o in orders], [("ordered", True), ("partly_received", False), ("draft", False)])
        call_command("seed_demo", stdout=StringIO())
        self.assertEqual((orders.count(), Receipt.objects.count()), (3, 1))

    def test_no_role_but_super_admin_both_orders_and_receives(self):
        call_command("seed_roles", stdout=StringIO())
        def roles(key):
            return set(Group.objects.filter(permissions__content_type__app_label="purchasing", permissions__codename=key).values_list("name", flat=True))
        self.assertEqual(roles("change_purchaseorder"), {"Super Admin", "Buyer"})
        self.assertEqual(roles("add_receipt"), {"Super Admin", "Stock Manager", "Stock Staff"})
        self.assertEqual(roles("undo_receipt"), {"Super Admin", "Stock Manager"})
