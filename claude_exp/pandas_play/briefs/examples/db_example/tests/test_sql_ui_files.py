"""Tests for sql_ui file commands: Copy / Rename / Delete (endpoints and the
right-click menu, including what happens to open tabs).

Run:  python3 -m pytest tests/test_sql_ui_files.py -v   (from db_example/)
"""
import re
import unittest

from test_sql_ui import UiCase


class FilesCase(UiCase):
    def put(self, name, text="x"):
        path = self.scripts / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path


class TestCopy(FilesCase):
    def test_copy_makes_identical_file_and_keeps_original(self):
        self.put("a.sql", "hello")
        self.assertEqual(self.call("POST", "/api/copy", {"name": "a.sql", "to": "b.sql"})[0], 200)
        self.assertEqual((self.scripts / "b.sql").read_text(), "hello")
        self.assertTrue((self.scripts / "a.sql").exists())

    def test_copy_into_other_existing_folder(self):
        self.put("a.sql", "hello")
        (self.scripts / "sub").mkdir()
        self.assertEqual(self.call("POST", "/api/copy", {"name": "a.sql", "to": "sub/a.sql"})[0], 200)
        self.assertEqual((self.scripts / "sub" / "a.sql").read_text(), "hello")

    def test_copy_never_overwrites(self):
        self.put("a.sql", "one")
        self.put("b.sql", "two")
        self.assertEqual(self.call("POST", "/api/copy", {"name": "a.sql", "to": "b.sql"})[0], 409)
        self.assertEqual((self.scripts / "b.sql").read_text(), "two")

    def test_copy_errors(self):
        self.put("a.sql")
        self.assertEqual(self.call("POST", "/api/copy", {"name": "nope.sql", "to": "b.sql"})[0], 404)
        self.assertEqual(self.call("POST", "/api/copy", {"name": "a.sql", "to": "nofolder/b.sql"})[0], 400)
        for bad in ("../x.sql", "b.txt", "", None, ".hidden.sql", "/abs.sql"):
            with self.subTest(to=bad):
                self.assertEqual(self.call("POST", "/api/copy", {"name": "a.sql", "to": bad})[0], 400)
        self.assertEqual(self.call("POST", "/api/copy", {"name": "../a.sql", "to": "b.sql"})[0], 400)


class TestRename(FilesCase):
    def test_rename_moves_file(self):
        self.put("a.sql", "hello")
        self.assertEqual(self.call("POST", "/api/rename", {"name": "a.sql", "to": "b.sql"})[0], 200)
        self.assertFalse((self.scripts / "a.sql").exists())
        self.assertEqual((self.scripts / "b.sql").read_text(), "hello")

    def test_rename_across_folders_is_a_move(self):
        self.put("a.sql", "hello")
        (self.scripts / "sub").mkdir()
        self.assertEqual(self.call("POST", "/api/rename", {"name": "a.sql", "to": "sub/a.sql"})[0], 200)
        self.assertTrue((self.scripts / "sub" / "a.sql").exists())

    def test_rename_never_overwrites(self):
        self.put("a.sql", "one")
        self.put("b.sql", "two")
        self.assertEqual(self.call("POST", "/api/rename", {"name": "a.sql", "to": "b.sql"})[0], 409)
        self.assertEqual((self.scripts / "a.sql").read_text(), "one")
        self.assertEqual((self.scripts / "b.sql").read_text(), "two")

    def test_rename_to_itself_is_409_not_data_loss(self):
        self.put("a.sql", "one")
        self.assertEqual(self.call("POST", "/api/rename", {"name": "a.sql", "to": "a.sql"})[0], 409)
        self.assertEqual((self.scripts / "a.sql").read_text(), "one")

    def test_rename_errors(self):
        self.put("a.sql")
        self.assertEqual(self.call("POST", "/api/rename", {"name": "nope.sql", "to": "b.sql"})[0], 404)
        self.assertEqual(self.call("POST", "/api/rename", {"name": "a.sql", "to": "../b.sql"})[0], 400)
        self.assertEqual(self.call("POST", "/api/rename", {"name": "a.sql", "to": "nofolder/b.sql"})[0], 400)

    def test_rename_folder(self):
        self.put("old/a.sql", "hello")
        self.assertEqual(self.call("POST", "/api/rename", {"name": "old", "to": "new", "dir": True})[0], 200)
        self.assertEqual((self.scripts / "new" / "a.sql").read_text(), "hello")
        self.assertFalse((self.scripts / "old").exists())

    def test_rename_folder_errors(self):
        self.put("old/a.sql")
        (self.scripts / "taken").mkdir()
        call = lambda body: self.call("POST", "/api/rename", {"dir": True, **body})[0]
        self.assertEqual(call({"name": "old", "to": "taken"}), 409)
        self.assertEqual(call({"name": "nope", "to": "x"}), 404)
        self.assertEqual(call({"name": "old", "to": "../x"}), 400)
        self.assertEqual(call({"name": "old", "to": "a/b"}), 400)       # parent must exist
        self.assertEqual(call({"name": "", "to": "x"}), 400)
        self.assertEqual(call({"name": ".", "to": "x"}), 400)
        self.assertEqual(call({"name": "old/a.sql", "to": "x"}), 404)    # a file is not a folder
        self.assertEqual(call({"name": "old", "to": "old/inner"}), 400)  # into itself


class TestDelete(FilesCase):
    def test_delete_script(self):
        self.put("a.sql")
        self.assertEqual(self.call("POST", "/api/delete", {"name": "a.sql"})[0], 200)
        self.assertFalse((self.scripts / "a.sql").exists())
        _, listing = self.call("GET", "/api/scripts")
        self.assertEqual(listing["scripts"], [])

    def test_delete_errors(self):
        self.assertEqual(self.call("POST", "/api/delete", {"name": "nope.sql"})[0], 404)
        for bad in ("../a.sql", "a.txt", "", None):
            with self.subTest(name=bad):
                self.assertEqual(self.call("POST", "/api/delete", {"name": bad})[0], 400)

    def test_delete_empty_folder(self):
        (self.scripts / "empty").mkdir()
        self.assertEqual(self.call("POST", "/api/delete", {"name": "empty", "dir": True})[0], 200)
        self.assertFalse((self.scripts / "empty").exists())

    def test_delete_non_empty_folder_refused(self):
        self.put("full/a.sql")
        status, data = self.call("POST", "/api/delete", {"name": "full", "dir": True})
        self.assertEqual(status, 400)
        self.assertIn("not empty", data["error"])
        self.assertTrue((self.scripts / "full" / "a.sql").exists())

    def test_delete_folder_errors(self):
        for bad in ("", ".", "..", "../x"):
            with self.subTest(name=bad):
                self.assertEqual(self.call("POST", "/api/delete", {"name": bad, "dir": True})[0], 400)
        self.assertTrue(self.scripts.exists())


class TestBrowserMenu(FilesCase):
    timeout = 4

    def setUp(self):
        super().setUp()
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("playwright not installed")
        self.pw = sync_playwright().start()
        try:
            self.browser = self.pw.chromium.launch()
        except Exception as e:
            self.pw.stop()
            self.skipTest(f"chromium not available: {e}")
        self.page = self.browser.new_page()
        self.msgs, self.defaults, self.answer, self.dismiss = [], [], None, False
        self.page.on("dialog", self.on_dialog)
        self.put("a.sql", "PRAGMA print = 'orig';")
        (self.scripts / "emptydir").mkdir()
        self.put("full/x.sql", "x")
        self.page.goto(f"http://127.0.0.1:{self.port}/")
        self.page.wait_for_selector("#side div")

    def tearDown(self):
        self.browser.close()
        self.pw.stop()
        super().tearDown()

    def on_dialog(self, d):
        self.msgs.append(d.message)
        self.defaults.append(d.default_value)
        if self.dismiss:
            d.dismiss()
        else:
            d.accept(self.answer if self.answer is not None else "")

    def menu(self, text):
        row = self.page.locator("#side div", has_text=re.compile(r"(^|\s)" + re.escape(text) + r"$"))
        row.first.click(button="right")
        self.page.wait_for_selector("#ctxmenu")

    def items(self):
        return self.page.eval_on_selector_all("#ctxmenu .ctx-item", "els => els.map(e => e.textContent)")

    def choose(self, item, answer=None, accept=True):
        """click a menu item; answer the prompt/confirm it raises (every dialog it
        raises gets the same answer). Returns the first dialog message."""
        self.msgs.clear()
        self.defaults.clear()
        self.answer, self.dismiss = answer, not accept
        self.page.click(f'#ctxmenu .ctx-item:text-is("{item}")')
        self.page.wait_for_timeout(600)
        return self.msgs[0] if self.msgs else None

    def tab_names(self):
        return self.page.eval_on_selector_all("#tabs .tab", "els => els.map(e => e.childNodes[0].textContent)")

    def open_a(self):
        self.page.click('#side div[data-path="a.sql"]')
        self.page.wait_for_selector("#tabs .tab.active")

    def test_menu_items_for_script_and_folder(self):
        self.menu("a.sql")
        self.assertEqual(self.items(), ["Copy…", "Rename…", "Delete"])
        self.page.keyboard.press("Escape")
        self.assertEqual(self.page.locator("#ctxmenu").count(), 0)
        self.menu("emptydir")
        self.assertEqual(self.items(), ["Rename…", "Delete"])
        self.page.mouse.click(600, 300)
        self.assertEqual(self.page.locator("#ctxmenu").count(), 0)

    def test_rename_open_clean_tab_follows(self):
        self.open_a()
        self.menu("a.sql")
        self.choose("Rename…", "b.sql")
        self.assertTrue((self.scripts / "b.sql").exists() and not (self.scripts / "a.sql").exists())
        self.assertEqual(self.tab_names(), ["b.sql"])
        self.assertTrue(self.page.is_visible('#side div[data-path="b.sql"]'))

    def test_rename_keeps_unsaved_edits_and_saves_to_new_name(self):
        self.open_a()
        self.page.fill("#editor", "PRAGMA print = 'edited';")
        self.menu("a.sql")
        self.choose("Rename…", "b.sql")
        self.assertIn("*", self.page.inner_text(".tab.active"))
        self.assertIn("edited", self.page.input_value("#editor"))
        self.page.click("#save")
        self.page.wait_for_function("!document.querySelector('.tab.active').innerText.includes('*')")
        self.assertIn("edited", (self.scripts / "b.sql").read_text())
        self.assertFalse((self.scripts / "a.sql").exists())

    def test_delete_clean_tab_closes(self):
        self.open_a()
        self.menu("a.sql")
        msg = self.choose("Delete")
        self.assertIn("a.sql", msg)
        self.assertFalse((self.scripts / "a.sql").exists())
        self.assertEqual(self.tab_names(), [])

    def test_delete_dirty_tab_becomes_untitled_keeping_text(self):
        self.open_a()
        self.page.fill("#editor", "PRAGMA print = 'precious';")
        self.menu("a.sql")
        self.choose("Delete")
        self.assertFalse((self.scripts / "a.sql").exists())
        self.assertEqual(len(self.tab_names()), 1)
        self.assertTrue(self.tab_names()[0].startswith("untitled-"))
        self.assertIn("precious", self.page.input_value("#editor"))

    def test_delete_cancelled_keeps_file(self):
        self.menu("a.sql")
        self.choose("Delete", accept=False)
        self.assertTrue((self.scripts / "a.sql").exists())

    def test_copy_creates_file_and_leaves_tab_on_original(self):
        self.open_a()
        self.menu("a.sql")
        self.choose("Copy…", "a2.sql")
        self.assertEqual(self.defaults[0], "a_copy.sql")   # suggested name shown in the prompt
        self.assertEqual((self.scripts / "a2.sql").read_text(), "PRAGMA print = 'orig';")
        self.assertEqual(self.tab_names(), ["a.sql"])
        self.assertTrue(self.page.is_visible('#side div[data-path="a2.sql"]'))


    def test_rename_folder_updates_tabs_inside(self):
        self.page.click('#side div[data-path="full/x.sql"]')
        self.page.wait_for_selector("#tabs .tab.active")
        self.menu("full")
        self.choose("Rename…", "renamed")
        self.assertTrue((self.scripts / "renamed" / "x.sql").exists())
        self.assertEqual(self.tab_names(), ["renamed/x.sql"])

    def test_delete_non_empty_folder_shows_error_and_keeps_it(self):
        self.menu("full")
        self.choose("Delete")                 # confirm, then the server's refusal is alerted
        self.assertTrue((self.scripts / "full" / "x.sql").exists())
        self.assertTrue(any("not empty" in m for m in self.msgs))

    def test_failed_rename_reports_and_changes_nothing(self):
        self.put("b.sql", "other")
        self.open_a()
        self.menu("a.sql")
        self.choose("Rename…", "b.sql")
        self.assertEqual((self.scripts / "b.sql").read_text(), "other")
        self.assertEqual(self.tab_names(), ["a.sql"])
        self.assertTrue(any("exists" in m for m in self.msgs))

    # ---- keyboard: F2 renames, Delete deletes the focused sidebar row ----
    def row(self, text):
        return self.page.locator("#side div", has_text=re.compile(r"(^|\s)" + re.escape(text) + r"$")).first

    def key(self, key, answer=None, accept=True):
        self.msgs.clear()
        self.defaults.clear()
        self.answer, self.dismiss = answer, not accept
        self.page.keyboard.press(key)
        self.page.wait_for_timeout(600)

    def test_f2_renames_focused_row(self):
        self.open_a()
        self.row("a.sql").click()
        self.key("F2", "b.sql")
        self.assertEqual(self.defaults[0], "a.sql")
        self.assertTrue((self.scripts / "b.sql").exists() and not (self.scripts / "a.sql").exists())
        self.assertEqual(self.tab_names(), ["b.sql"])

    def test_f2_in_editor_renames_open_script(self):
        self.open_a()
        self.page.click("#editor")
        self.key("F2", "b.sql")
        self.assertTrue((self.scripts / "b.sql").exists())

    def test_delete_key_deletes_focused_script_after_confirm(self):
        self.row("a.sql").click()
        self.key("Delete")
        self.assertIn("a.sql", self.msgs[0])
        self.assertFalse((self.scripts / "a.sql").exists())

    def test_delete_key_confirm_cancelled_keeps_file(self):
        self.row("a.sql").click()
        self.key("Delete", accept=False)
        self.assertTrue((self.scripts / "a.sql").exists())

    def test_delete_key_in_editor_edits_text_not_files(self):
        self.open_a()
        self.page.click("#editor")
        self.page.keyboard.press("Control+Home")
        self.key("Delete")
        self.assertEqual(self.msgs, [])
        self.assertTrue((self.scripts / "a.sql").exists())
        self.assertEqual(self.page.input_value("#editor"), "RAGMA print = 'orig';")   # one char gone

    def test_delete_key_without_focused_row_does_nothing(self):
        self.open_a()
        self.page.click("#tabs .tab.active")       # focus leaves the sidebar
        self.key("Delete")
        self.assertEqual(self.msgs, [])
        self.assertTrue((self.scripts / "a.sql").exists())

    def test_delete_key_on_focused_empty_folder(self):
        self.row("emptydir").click()               # click also toggles it; focus must survive
        self.key("Delete")
        self.assertFalse((self.scripts / "emptydir").exists())

    def test_f2_on_focused_folder_renames_it(self):
        self.row("emptydir").click()
        self.key("F2", "renamed_dir")
        self.assertTrue((self.scripts / "renamed_dir").is_dir())


if __name__ == "__main__":
    unittest.main()
