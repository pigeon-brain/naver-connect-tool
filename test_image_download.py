import hashlib
import io
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import image_download as image


class ImagePreparationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.target = self.directory / image.IMAGE_NAME
        self.data = b'known verified image'
        self.archive = b'pinned test archive'
        self.patcher = patch.multiple(
            image, IMAGE_SIZE=len(self.data), IMAGE_HASH=hashlib.sha256(self.data).hexdigest(),
            ARCHIVE_SIZE=len(self.archive), ARCHIVE_HASH=hashlib.sha256(self.archive).hexdigest(),
        )
        self.patcher.start()
        self.addCleanup(self.patcher.stop)

    def prepare(self):
        return image.prepare_image(emit=lambda message: None, directory=self.directory)

    def fake_download(self, content):
        response = MagicMock()
        response.read.side_effect = io.BytesIO(content).read
        response.__enter__.return_value = response
        response.geturl.return_value = 'https://mirror.dl.sourceforge.net/verified.7z'
        response.headers = {}
        return patch.object(image, 'urlopen', return_value=response)

    def fake_archive(self, member_name=image.IMAGE_NAME, data=None, *, symlink=False):
        entry = SimpleNamespace(filename=member_name, uncompressed=len(self.data),
                                is_file=not symlink, is_symlink=symlink)
        archive = MagicMock()
        archive.list.return_value = [entry]
        archive.extract.side_effect = lambda path, targets: (path / targets[0]).write_bytes(
            self.data if data is None else data
        )
        module = MagicMock()
        module.SevenZipFile.return_value.__enter__.return_value = archive
        return archive, patch.dict('sys.modules', {'py7zr': module})

    def test_prepares_and_reuses_only_verified_image(self):
        archive, dependency = self.fake_archive()
        with dependency, self.fake_download(self.archive) as download:
            self.assertEqual(self.prepare(), self.target)
            self.assertEqual(self.prepare(), self.target)
            download.assert_called_once()
        self.assertEqual(self.target.read_bytes(), self.data)
        self.assertEqual(list(self.directory.iterdir()), [self.target])
        self.assertEqual(archive.extract.call_args.kwargs['targets'], [image.IMAGE_NAME])

    def test_rejects_saved_image_with_wrong_hash_and_preserves_it(self):
        corrupted = self.data[::-1]
        self.target.write_bytes(corrupted)
        with patch.object(image, 'urlopen') as download:
            with self.assertRaisesRegex(ValueError, 'Image SHA-256'):
                self.prepare()
            download.assert_not_called()
        self.assertEqual(self.target.read_bytes(), corrupted)

    def test_rejects_incomplete_and_oversized_downloads_and_can_retry(self):
        _, dependency = self.fake_archive()
        with dependency:
            for content in (self.archive[:-1], self.archive + b'!'):
                with self.subTest(size=len(content)), self.fake_download(content):
                    with self.assertRaisesRegex(ValueError, 'download'):
                        self.prepare()
                    self.assertEqual(list(self.directory.iterdir()), [])
            with self.fake_download(self.archive):
                self.assertEqual(self.prepare(), self.target)

    def test_rejects_corrupt_archive_before_extraction(self):
        archive, dependency = self.fake_archive()
        with dependency, self.fake_download(self.archive[::-1]):
            with self.assertRaisesRegex(ValueError, 'Archive SHA-256'):
                self.prepare()
        self.assertEqual(list(self.directory.iterdir()), [])
        archive.extract.assert_not_called()

    def test_rejects_traversal_and_symbolic_links(self):
        for name, symlink in (('../outside.img', False), (image.IMAGE_NAME, True)):
            with self.subTest(name=name, symlink=symlink):
                archive, dependency = self.fake_archive(name, symlink=symlink)
                with dependency, self.fake_download(self.archive):
                    with self.assertRaisesRegex(ValueError, 'Unexpected image archive entry'):
                        self.prepare()
                self.assertEqual(list(self.directory.iterdir()), [])
                archive.extract.assert_not_called()

    def test_rejects_wrong_size_and_hash_after_extraction(self):
        for data, error in ((self.data[:-1], 'Unexpected image file or size'),
                            (self.data[::-1], 'Image SHA-256')):
            with self.subTest(error=error):
                _, dependency = self.fake_archive(data=data)
                with dependency, self.fake_download(self.archive):
                    with self.assertRaisesRegex(ValueError, error):
                        self.prepare()
                self.assertEqual(list(self.directory.iterdir()), [])


if __name__ == '__main__':
    unittest.main()
