"""'Run selected & table': run only the selected text of the open script as a
temporary script, show the last result set as a table. The script itself is
never saved by it, and a tab with unsaved edits stays unsaved.

Run:  python3 -m pytest tests/test_sql_ui_selection.py -v   (from db_example/)
"""
import json
import unittest

from test_sql_ui import UiCase


class SelectionApi(UiCase):
    def body(self, text, name="s.sql", **kw):
        body = {"name": name, "text": text, "conn": "sqlite_tmp"}
        body.update(kw)
        return body

    def listing(self):
        return sorted(p.name for p in self.scripts.iterdir())

    def test_runs_only_the_selected_text_and_returns_a_table(self):
        status, data = self.call("POST", "/api/run_selection_table", self.body("SELECT 2 AS b, 'x' AS c"))
        self.assertEqual(status, 200)
        self.assertEqual(data["exit"], 0, data["output"])
        self.assertEqual(data["table"]["columns"], ["b", "c"])
        self.assertEqual(data["table"]["rows"], [["2", "x"]])

    def test_never_writes_the_script(self):
        path = self.scripts / "s.sql"
        path.write_text("ORIGINAL", encoding="utf-8")
        self.call("POST", "/api/run_selection_table", self.body("SELECT 1 AS a"))
        self.assertEqual(path.read_text(encoding="utf-8"), "ORIGINAL")

    def test_script_need_not_exist_and_no_temp_files_are_left(self):
        (self.scripts / "keep.sql").write_text("x")
        before = self.listing()
        status, data = self.call("POST", "/api/run_selection_table", self.body("SELECT 1 AS a", name="new.sql"))
        self.assertEqual((status, data["exit"]), (200, 0))
        self.assertEqual(self.listing(), before)           # no new.sql, no hidden temp script

    def test_untitled_tab_has_no_name(self):
        status, data = self.call("POST", "/api/run_selection_table", self.body("SELECT 7 AS a", name=None))
        self.assertEqual((status, data["exit"]), (200, 0))
        self.assertEqual(data["table"]["rows"], [["7"]])

    def test_multiple_statements_show_the_last_result(self):
        text = "CREATE TABLE t (a INTEGER);\nINSERT INTO t VALUES (1), (2);\nSELECT a FROM t ORDER BY a;"
        _, data = self.call("POST", "/api/run_selection_table", self.body(text))
        self.assertEqual(data["table"]["rows"], [["1"], ["2"]])

    def test_selection_without_trailing_semicolon_or_with_comment_works(self):
        for text in ("SELECT 1 AS a", "SELECT 1 AS a;", "SELECT 1 AS a -- note"):
            with self.subTest(text=text):
                _, data = self.call("POST", "/api/run_selection_table", self.body(text))
                self.assertEqual(data["exit"], 0, data["output"])
                self.assertEqual(data["table"]["rows"], [["1"]])

    def test_relative_include_resolves_next_to_the_script(self):
        (self.scripts / "sub").mkdir()
        (self.scripts / "sub" / "inc.sql").write_text("SELECT 5 AS five;")
        _, data = self.call("POST", "/api/run_selection_table",
                            self.body("PRAGMA include = 'inc.sql';", name="sub/r.sql"))
        self.assertEqual(data["exit"], 0, data["output"])
        self.assertEqual(data["table"]["rows"], [["5"]])

    def test_sql_error_is_a_nonzero_exit_without_a_table(self):
        _, data = self.call("POST", "/api/run_selection_table", self.body("SELEKT 1"))
        self.assertNotEqual(data["exit"], 0)
        self.assertNotIn("table", data)

    def test_no_result_set_has_no_table(self):
        _, data = self.call("POST", "/api/run_selection_table", self.body("PRAGMA print = 'hi';"))
        self.assertNotIn("table", data)

    def test_validation(self):
        call = lambda body: self.call("POST", "/api/run_selection_table", body)[0]
        self.assertEqual(call(self.body("")), 400)                       # nothing selected
        self.assertEqual(call(self.body("   \n ")), 400)
        self.assertEqual(call(self.body(None)), 400)
        self.assertEqual(call(self.body("SELECT 1", conn="nope")), 400)
        self.assertEqual(call(self.body("SELECT 1", conn=None)), 400)
        self.assertEqual(call(self.body("SELECT 1", name="../x.sql")), 400)
        self.assertEqual(call(self.body("SELECT 1", name="nofolder/x.sql")), 400)

    def test_connection_needing_credentials_asks_for_them(self):
        self.conns.write_text(json.dumps({
            "sqlite_tmp": {"driver": "sqlite", "config": str(self.cfg), "db": "t"},
            "dead_mysql": {"driver": "mysql", "host": "127.0.0.1", "port": 1}}))
        status, data = self.call("POST", "/api/run_selection_table", self.body("SELECT 1", conn="dead_mysql"))
        self.assertEqual(status, 401)
        self.assertTrue(data["needs_credentials"])


class SelectionBrowser(UiCase):
    timeout = 20
    SCRIPT = "SELECT 1 AS first_col;\nSELECT 2 AS second_col;\n"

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
        (self.scripts / "a.sql").write_text(self.SCRIPT, encoding="utf-8")
        self.page.goto(f"http://127.0.0.1:{self.port}/")
        self.page.wait_for_selector("#side div")

    def tearDown(self):
        self.browser.close()
        self.pw.stop()
        super().tearDown()

    def open_a(self, conn=True):
        p = self.page
        p.click('#side div[data-path="a.sql"]')
        p.wait_for_selector("#tabs .tab.active")
        if conn:
            p.select_option("#conn", "sqlite_tmp")

    def select_second_line(self):
        self.page.evaluate("""() => { const e = document.querySelector('#editor'); e.focus();
            const i = e.value.indexOf('SELECT 2'); e.setSelectionRange(i, e.value.length); }""")

    def disabled(self):
        return self.page.is_disabled("#runsel")

    def test_button_follows_the_selection(self):
        p = self.page
        self.open_a()
        self.assertTrue(self.disabled())                              # nothing selected
        self.select_second_line()
        p.wait_for_function("!document.querySelector('#runsel').disabled")
        p.evaluate("() => { const e = document.querySelector('#editor'); e.setSelectionRange(3, 3); }")
        p.wait_for_function("document.querySelector('#runsel').disabled")   # empty selection again

    def test_whitespace_only_selection_does_not_enable_it(self):
        self.open_a()
        self.page.fill("#editor", "SELECT 1;\n\n    \n")
        self.page.evaluate("""() => { const e = document.querySelector('#editor');
            e.setSelectionRange(e.value.indexOf('\\n\\n') + 1, e.value.length); }""")
        self.page.wait_for_timeout(300)
        self.assertTrue(self.disabled())

    def test_button_needs_a_connection(self):
        self.open_a(conn=False)
        self.select_second_line()
        self.page.wait_for_timeout(300)
        self.assertTrue(self.disabled())
        self.page.select_option("#conn", "sqlite_tmp")
        self.page.wait_for_function("!document.querySelector('#runsel').disabled")

    def test_runs_only_the_selection_and_shows_the_table(self):
        p = self.page
        self.open_a()
        self.select_second_line()
        p.wait_for_function("!document.querySelector('#runsel').disabled")
        p.click("#runsel")
        p.wait_for_function("document.querySelector('#status').innerText.includes('exit 0')")
        p.wait_for_selector("#grid th, table th")
        text = p.inner_text("body")
        self.assertIn("second_col", text)
        self.assertNotIn("first_col", p.inner_text("#grid") if p.locator("#grid").count() else "")

    def test_script_on_disk_and_tab_state_are_untouched(self):
        p = self.page
        self.open_a()
        p.fill("#editor", self.SCRIPT + "-- unsaved edit\n")          # tab is now dirty
        self.select_second_line()
        p.wait_for_function("!document.querySelector('#runsel').disabled")
        p.click("#runsel")
        p.wait_for_function("document.querySelector('#status').innerText.includes('exit 0')")
        self.assertEqual((self.scripts / "a.sql").read_text(encoding="utf-8"), self.SCRIPT)   # not saved
        self.assertIn("*", p.inner_text(".tab.active"))                # still dirty
        self.assertIn("unsaved edit", p.input_value("#editor"))        # text intact

    def test_clean_tab_stays_clean(self):
        p = self.page
        self.open_a()
        self.select_second_line()
        p.wait_for_function("!document.querySelector('#runsel').disabled")
        p.click("#runsel")
        p.wait_for_function("document.querySelector('#status').innerText.includes('exit 0')")
        self.assertNotIn("*", p.inner_text(".tab.active"))
        self.assertEqual(p.input_value("#editor"), self.SCRIPT)

    def test_keyboard_selection_works_too(self):
        p = self.page
        self.open_a()
        p.click("#editor")
        p.keyboard.press("Control+Home")
        p.keyboard.press("Shift+End")                                 # first line only
        p.wait_for_function("!document.querySelector('#runsel').disabled")
        p.click("#runsel")
        p.wait_for_function("document.querySelector('#status').innerText.includes('exit 0')")
        self.assertIn("first_col", p.inner_text("body"))

    def test_selection_survives_the_run_so_it_can_be_run_again(self):
        p = self.page
        self.open_a()
        self.select_second_line()
        p.wait_for_function("!document.querySelector('#runsel').disabled")
        before = p.evaluate("() => { const e = document.querySelector('#editor'); return [e.selectionStart, e.selectionEnd]; }")
        p.click("#runsel")
        p.wait_for_function("document.querySelector('#status').innerText.includes('exit 0')")
        after = p.evaluate("() => { const e = document.querySelector('#editor'); return [e.selectionStart, e.selectionEnd]; }")
        self.assertEqual(before, after)
        self.assertFalse(self.disabled())                              # ready to run it again

    def test_status_says_it_was_a_selection(self):
        p = self.page
        self.open_a()
        self.select_second_line()
        p.wait_for_function("!document.querySelector('#runsel').disabled")
        p.click("#runsel")
        p.wait_for_function("document.querySelector('#status').innerText.includes('exit 0')")
        self.assertIn("selection", p.inner_text("#status"))


if __name__ == "__main__":
    unittest.main()
