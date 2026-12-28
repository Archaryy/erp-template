from decimal import Decimal
from io import StringIO

from django.contrib.auth.models import Group, Permission, User
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse

from apps.core.models import AuditLog, Notification
from apps.sales.models import Product

from .levels import level_of, low, with_levels
from .models import StockItem, StockMovement
from .services import StockRefused, count_stock, move_stock, reverse_movement, start_counting, stop_counting

VIEW = ["view_stockitem", "view_stockmovement"]
MOVE = VIEW + ["add_stockmovement"]
ALL = MOVE + ["add_stockitem", "change_stockitem", "delete_stockitem", "correct_stock"]


class StockTestCase(TestCase):
    def make_user(self, username, keys):
        user = User.objects.create_user(username, password="x")
        user.user_permissions.set(Permission.objects.filter(content_type__app_label="stock", codename__in=keys))
        return user

    def setUp(self):
        self.manager = self.make_user("manager", ALL)
        self.staff = self.make_user("staff", MOVE)
        self.looker = self.make_user("looker", VIEW)
        self.chair = Product.objects.create(sku="CH", name="Chair", unit="pcs", unit_price=50)
        self.item = start_counting(self.chair, minimum=5, opening=20, recorded_by=self.manager)

    def move(self, kind, quantity, item=None, **details):
        return move_stock(item or self.item, kind=kind, quantity=Decimal(str(quantity)), recorded_by=self.staff, **details)

    def post(self, name, record, **data):
        return self.client.post(reverse(f"stock:{name}", args=[record.pk]), data, follow=True)

    def refused(self, text):
        return self.assertRaisesMessage(StockRefused, text)


class LevelTests(StockTestCase):
    """The level is the sum of the movements, to the cent, and never below zero."""

    def test_in_and_out_change_the_level(self):
        self.move("in", 10)
        out = self.move("out", 7.5)
        self.assertEqual(out.quantity, Decimal("-7.50"))
        self.assertEqual(level_of(self.item), Decimal("22.50"))
        self.assertEqual(with_levels().get().level, Decimal("22.50"))

    def test_you_cannot_take_out_more_than_there_is(self):
        with self.refused("only 20 pcs"):
            self.move("out", 20.01)
        self.move("out", 20)
        self.assertEqual(level_of(self.item), 0)

    def test_nothing_strange_gets_in(self):
        for kind, quantity in (("in", 0), ("in", -5), ("out", -5), ("count", 5), ("gift", 5)):
            with self.subTest(kind=kind, quantity=quantity), self.assertRaises(StockRefused):
                self.move(kind, quantity)
        for kind, quantity in (("in", -1), ("out", 1), ("in", 0), ("count", 0), ("gift", 1)):
            with self.subTest(database=kind, quantity=quantity), self.assertRaises(IntegrityError), transaction.atomic():
                StockMovement.objects.create(item=self.item, kind=kind, quantity=quantity)

    def test_small_amounts_add_up_exactly(self):
        """0.1 + 0.2 must be 0.3, also where the database adds up in floats."""
        beans = start_counting(Product.objects.create(sku="B", name="Beans", unit="kg", unit_price=9), minimum=Decimal("0.3"))
        self.move("in", 0.1, beans)
        self.move("in", 0.2, beans)
        self.assertEqual(level_of(beans), Decimal("0.30"))
        self.assertIn(beans, low(with_levels()))

    def test_low_means_at_or_below_the_minimum_and_on_sale(self):
        self.assertNotIn(self.item, low(with_levels()))
        self.move("out", 15)  # exactly the minimum
        self.assertIn(self.item, low(with_levels()))
        Product.objects.update(is_active=False)
        self.assertNotIn(self.item, low(with_levels()))


class CountAndReverseTests(StockTestCase):
    """Mistakes are corrected with a new entry that says why. Nothing is edited or deleted."""

    def test_a_count_adds_the_difference(self):
        entry = count_stock(self.item, counted=Decimal("17"), recorded_by=self.manager, reason=" Three broken ")
        self.assertEqual((entry.kind, entry.quantity, entry.reason, entry.recorded_by), ("count", -3, "Three broken", self.manager))
        self.assertEqual(level_of(self.item), 17)
        with self.refused("nothing to correct"):
            count_stock(self.item, counted=Decimal("17"), recorded_by=self.manager, reason="Again")
        with self.refused("Say why"):
            count_stock(self.item, counted=Decimal("16"), recorded_by=self.manager, reason="  ")
        with self.refused("less than zero"):
            count_stock(self.item, counted=Decimal("-1"), recorded_by=self.manager, reason="x")

    def test_reversing_keeps_both_entries_and_works_once(self):
        entry = self.move("in", 10, reference="D-1")
        with self.refused("Say why"):
            reverse_movement(entry, recorded_by=self.manager, reason=" ")
        back = reverse_movement(entry, recorded_by=self.manager, reason="Typed twice")
        self.assertEqual((back.quantity, back.kind, back.reverses, back.reference), (-10, "in", entry, "D-1"))
        self.assertEqual((level_of(self.item), self.item.movements.count()), (20, 3))
        with self.refused("already been reversed"):
            reverse_movement(entry, recorded_by=self.manager, reason="x")
        with self.refused("itself a reversal"):
            reverse_movement(back, recorded_by=self.manager, reason="x")

    def test_goods_that_already_left_cannot_be_unreceived(self):
        entry = self.move("in", 10)
        self.move("out", 25)
        with self.refused("only 5 pcs"):
            reverse_movement(entry, recorded_by=self.manager, reason="x")

    def test_an_entry_from_before_a_count_stays(self):
        """The count already put the mistake right. Reversing it too would correct it twice."""
        entry = self.move("in", 10)
        count = count_stock(self.item, counted=Decimal("20"), recorded_by=self.manager, reason="Ten too many")
        with self.refused("counted after this entry"):
            reverse_movement(entry, recorded_by=self.manager, reason="x")
        reverse_movement(count, recorded_by=self.manager, reason="Counted the wrong shelf")
        reverse_movement(entry, recorded_by=self.manager, reason="Now it is fine")
        self.assertEqual(level_of(self.item), 20)

    def test_an_entry_made_by_a_document_is_only_undone_there(self):
        entry = self.move("in", 10, document="PO-1")
        self.client.force_login(self.manager)
        self.assertContains(self.post("movement_reverse", entry, reason="x"), "belongs to PO-1")
        with self.refused("belongs to"):
            reverse_movement(entry, recorded_by=self.manager, reason="x", document="PO-2")
        self.assertEqual(reverse_movement(entry, recorded_by=self.manager, reason="x", document="PO-1").document, "PO-1")

    def test_counting_starts_once_and_stops_only_without_history(self):
        with self.refused("already counted"):
            start_counting(self.chair)
        with self.refused("stays on record"):
            stop_counting(self.item)
        mistake = start_counting(Product.objects.create(sku="T", name="Training", unit_price=1))
        stop_counting(mistake)
        self.assertEqual(StockItem.objects.count(), 1)
        self.assertTrue(Product.objects.filter(sku="T").exists())


class LowStockMessageTests(StockTestCase):
    def test_managers_hear_once_when_it_runs_low(self):
        self.make_user("gone", ALL)
        User.objects.filter(username="gone").update(is_active=False)
        self.move("out", 14)  # 6 left
        self.assertEqual(Notification.objects.count(), 0)
        self.move("out", 1)  # 5 left: the minimum
        self.move("out", 1)  # still low, no second message
        message = Notification.objects.get()
        self.assertEqual((message.recipient, message.text), (self.manager, "Chair is low: 5 pcs left."))
        self.assertEqual(message.url, reverse("stock:item_detail", args=[self.item.pk]))
        self.move("in", 10)
        move_stock(self.item, kind="out", quantity=Decimal("12"), recorded_by=self.manager)  # they know, they did it
        self.assertEqual(Notification.objects.count(), 1)


class StockPageTests(StockTestCase):
    def test_staff_move_goods_but_do_not_correct(self):
        self.client.force_login(self.staff)
        self.assertContains(self.post("item_move", self.item, kind="in", quantity="5", reference="D-7"), "25 pcs")
        entry = StockMovement.objects.first()
        self.assertEqual((entry.recorded_by, entry.reference), (self.staff, "D-7"))
        self.assertContains(self.post("item_move", self.item, kind="out", quantity="99"), "There are only 25 pcs in stock.")
        page = self.client.get(reverse("stock:item_detail", args=[self.item.pk]))
        for text in ("Correct the level", "Reverse", "Change minimum", "Stop counting"):
            self.assertNotContains(page, text)
        self.assertEqual(self.post("item_count", self.item, **{"count-counted": "1", "count-reason": "x"}).status_code, 403)
        self.assertEqual(self.post("movement_reverse", entry, reason="x").status_code, 403)
        self.assertEqual(self.post("item_remove", self.item).status_code, 403)
        self.assertEqual(self.client.get(reverse("stock:item_edit", args=[self.item.pk])).status_code, 403)
        self.assertEqual(level_of(self.item), 25)

    def test_viewers_only_look_and_changes_are_post_only(self):
        self.client.force_login(self.looker)
        self.assertNotContains(self.client.get(reverse("stock:item_detail", args=[self.item.pk])), "Stock in or out")
        self.assertEqual(self.post("item_move", self.item, kind="in", quantity="5").status_code, 403)
        self.client.force_login(self.manager)
        entry = self.item.movements.get()
        for name, record in (("item_move", self.item), ("item_count", self.item), ("item_remove", self.item), ("movement_reverse", entry)):
            self.assertEqual(self.client.get(reverse(f"stock:{name}", args=[record.pk])).status_code, 405, name)
        self.client.logout()
        self.assertEqual(self.client.get(reverse("stock:item_list")).status_code, 302)

    def test_manager_runs_a_product_from_start_to_correction(self):
        self.client.force_login(self.manager)
        desk = Product.objects.create(sku="DE", name="Desk", unit="pcs", unit_price=90)
        old = Product.objects.create(sku="OLD", name="Old", unit_price=1, is_active=False)
        url = reverse("stock:item_create")
        for product in (self.chair, old):  # already counted, or not on sale
            self.assertContains(self.client.post(url, {"product": product.pk, "minimum": "1"}), "Select a valid choice")
        self.client.post(url, {"product": desk.pk, "minimum": "2", "opening": "8"})
        item = desk.stock_item
        self.assertEqual((level_of(item), item.minimum, item.movements.get().reason), (8, 2, "Opening stock"))
        self.client.post(reverse("stock:item_edit", args=[item.pk]), {"minimum": "3"})
        self.assertContains(self.post("item_count", item, **{"count-counted": "3", "count-reason": "Shelf fell"}), "Why: Shelf fell")
        self.assertContains(self.post("movement_reverse", item.movements.first(), reason="It was fine"), "(reversed)")
        item.refresh_from_db()
        self.assertEqual((level_of(item), item.minimum), (8, 3))
        self.assertTrue(AuditLog.objects.filter(model_name="StockMovement", action="created", user=self.manager).exists())

    def test_lists_filter_and_download(self):
        self.client.force_login(self.looker)
        start_counting(Product.objects.create(sku="LA", name="Lamp", unit_price=5), minimum=1)
        url = reverse("stock:item_list")
        for query, names in (({}, ["Chair", "Lamp"]), ({"low": "1"}, ["Lamp"]), ({"q": "cha"}, ["Chair"])):
            self.assertEqual([i.product.name for i in self.client.get(url, query).context["items"]], names, query)
        text = self.client.get(url, {"export": "csv", "low": "1"}).content.decode()
        self.assertIn("Lamp", text)
        self.assertNotIn("Chair", text)
        self.move("out", 1, reference="Shop")
        url = reverse("stock:movement_list")
        for query, n in (({}, 2), ({"kind": "out"}, 1), ({"q": "shop"}, 1), ({"q": "lamp"}, 0), ({"kind": "zzz"}, 2)):
            self.assertEqual(len(self.client.get(url, query).context["movements"]), n, query)


class SeededStockTests(TestCase):
    def test_demo_stock_is_added_once(self):
        call_command("seed_demo", stdout=StringIO())
        levels = {i.product.sku: i.level for i in with_levels().select_related("product")}
        self.assertEqual(levels, {"DEMO-CHAIR": 44, "DEMO-DESK": 4, "DEMO-COFFEE": Decimal("30.5"), "DEMO-LAMP": 0})
        n = StockMovement.objects.count()
        call_command("seed_demo", stdout=StringIO())
        self.assertEqual(StockMovement.objects.count(), n)

    def test_only_managers_may_correct(self):
        call_command("seed_roles", stdout=StringIO())
        def roles(key):
            return set(Group.objects.filter(permissions__codename=key).values_list("name", flat=True))
        self.assertEqual(roles("correct_stock"), {"Super Admin", "Stock Manager"})
        self.assertEqual(roles("add_stockmovement"), {"Super Admin", "Stock Manager", "Stock Staff"})
        self.assertEqual(roles("change_stockmovement") | roles("delete_stockmovement"), set())
