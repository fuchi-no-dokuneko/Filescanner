from pathlib import Path
import tempfile
import unittest

from analy import find_duplicates
from scan import scan_directory


class DuplicateDetectionTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_same_name_and_size_with_different_content_is_not_duplicate(self):
        first_dir = self.root / 'first'
        second_dir = self.root / 'second'
        first_dir.mkdir()
        second_dir.mkdir()
        (first_dir / 'same.txt').write_bytes(b'abc')
        (second_dir / 'same.txt').write_bytes(b'xyz')

        duplicates = find_duplicates(scan_directory(self.root))

        self.assertEqual({}, duplicates)

    def test_same_content_with_different_names_is_duplicate(self):
        (self.root / 'first.txt').write_bytes(b'identical content')
        (self.root / 'second.bin').write_bytes(b'identical content')

        scanned = scan_directory(self.root)
        duplicates = find_duplicates(scanned)

        self.assertTrue(all('sha256' in item for item in scanned))
        self.assertEqual(1, len(duplicates))
        duplicate_paths = next(iter(duplicates.values()))
        self.assertEqual(
            {str(self.root / 'first.txt'), str(self.root / 'second.bin')},
            set(duplicate_paths),
        )


if __name__ == '__main__':
    unittest.main()
