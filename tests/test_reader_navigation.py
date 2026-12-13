import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from reader_ui import PdfReader


class FakeNotebook:
    def __init__(self):
        self.selected = None

    def select(self, tab_id=None):
        if tab_id is not None:
            self.selected = tab_id
        return self.selected


class FolderNavigationTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.folder = Path(self.temp_dir.name)
        self.first = self.folder / "Alpha.PDF"
        self.second = self.folder / "bravo.pdf"
        self.last = self.folder / "Charlie.pdf"
        self.non_pdf = self.folder / "notes.txt"

        for path in (self.first, self.second, self.last, self.non_pdf):
            path.touch()

    def tearDown(self):
        self.temp_dir.cleanup()

    def make_reader(self, active_path, extra_tabs=None):
        active_state = SimpleNamespace(filepath=str(active_path))
        tabs = {"active": active_state}
        if extra_tabs:
            tabs.update(extra_tabs)

        reader = SimpleNamespace(
            tabs=tabs,
            notebook=FakeNotebook(),
            _get_tab=lambda: active_state,
            add_pdf_tab=Mock(),
        )
        return reader

    def test_opens_next_pdf_alphabetically(self):
        reader = self.make_reader(self.first)

        PdfReader.open_adjacent_pdf(reader, 1)

        reader.add_pdf_tab.assert_called_once_with(str(self.second))

    def test_previous_navigation_wraps_to_last_pdf(self):
        reader = self.make_reader(self.first)

        PdfReader.open_adjacent_pdf(reader, -1)

        reader.add_pdf_tab.assert_called_once_with(str(self.last))

    def test_selects_existing_target_tab_without_duplicate(self):
        reader = self.make_reader(
            self.first,
            {"bravo-tab": SimpleNamespace(filepath=str(self.second))},
        )

        PdfReader.open_adjacent_pdf(reader, 1)

        self.assertEqual(reader.notebook.selected, "bravo-tab")
        reader.add_pdf_tab.assert_not_called()

    def test_does_nothing_without_an_active_pdf(self):
        reader = self.make_reader(self.first)
        reader._get_tab = lambda: None

        result = PdfReader.open_adjacent_pdf(reader, 1)

        self.assertEqual(result, "break")
        reader.add_pdf_tab.assert_not_called()


if __name__ == "__main__":
    unittest.main()
