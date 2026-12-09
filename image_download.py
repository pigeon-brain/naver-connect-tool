"""Download and verify the supported Connect GSI without accessing the device."""

import os
import shutil
import tempfile
from pathlib import Path
from threading import Lock
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from os_install import IMAGE_HASH, IMAGE_SIZE, sha
from connect import BASE

IMAGE_NAME = 'LineageOS-22.2-20260105-VANILLA-EXT4-GSI.img'
ARCHIVE_NAME = IMAGE_NAME.removesuffix('.img') + '.7z'
DOWNLOAD_URL = (
    'https://downloads.sourceforge.net/project/misterztr-gsi/LineageOS/Android%2015/'
    + ARCHIVE_NAME
)
ARCHIVE_SIZE = 895742353
ARCHIVE_HASH = '024c216b348dd39c26164aaaabdcd2e3bb88abc97b5595fb46034d0aadc449f0'
IMAGE_DIR = BASE / 'vendor' / 'images'
CHUNK_SIZE = 1024 * 1024
_prepare_lock = Lock()


def _download(destination, emit):
    request = Request(DOWNLOAD_URL, headers={'User-Agent': 'Naver-Connect-Tool'})
    with urlopen(request, timeout=30) as response, destination.open('xb') as output:
        url = urlsplit(response.geturl())
        host = url.hostname or ''
        if url.scheme != 'https' or not host.endswith('.sourceforge.net'):
            raise ValueError('Unexpected image mirror')
        length = response.headers.get('Content-Length')
        if length is not None and length != str(ARCHIVE_SIZE):
            raise ValueError('Unexpected archive download size')
        received = 0
        last_report = 0
        while chunk := response.read(CHUNK_SIZE):
            received += len(chunk)
            if received > ARCHIVE_SIZE:
                raise ValueError('Archive download exceeds the expected size')
            output.write(chunk)
            percent = received * 100 // ARCHIVE_SIZE
            if percent >= last_report + 5 or percent == 100:
                emit(f'Downloading OS image {percent}%')
                last_report = percent
        if received != ARCHIVE_SIZE:
            raise ValueError('Incomplete archive download')


def _extract(py7zr, archive_path, directory):
    if archive_path.stat().st_size != ARCHIVE_SIZE or sha(archive_path) != ARCHIVE_HASH:
        raise ValueError('Archive SHA-256 verification failed')
    with py7zr.SevenZipFile(archive_path, 'r') as archive:
        files = archive.list()
        if len(files) != 1:
            raise ValueError('Unexpected archive contents')
        member = files[0]
        if (member.filename != IMAGE_NAME or member.uncompressed != IMAGE_SIZE
                or not member.is_file or member.is_symlink):
            raise ValueError('Unexpected image archive entry')
        archive.extract(path=directory, targets=[IMAGE_NAME])


def _verify_image(path):
    if path.is_symlink() or not path.is_file() or path.stat().st_size != IMAGE_SIZE:
        raise ValueError(f'Unexpected image file or size: {path}')
    if sha(path) != IMAGE_HASH:
        raise ValueError(f'Image SHA-256 verification failed: {path}')


def _publish(verified, target):
    try:
        if os.name == 'nt':
            verified.rename(target)
        else:
            os.link(verified, target)
    except FileExistsError:
        _verify_image(target)


def prepare_image(emit=print, *, directory=None):
    """Return the local image only after checking its expected size and SHA-256."""
    image_dir = Path(directory) if directory is not None else IMAGE_DIR
    target = image_dir / IMAGE_NAME
    with _prepare_lock:
        if target.exists() or target.is_symlink():
            emit('Verifying saved OS image')
            _verify_image(target)
        else:
            image_dir.mkdir(parents=True, exist_ok=True)
            if shutil.disk_usage(image_dir).free < ARCHIVE_SIZE + IMAGE_SIZE:
                raise OSError('At least 3.52 GB of free space is required for OS image preparation')
            try:
                import py7zr
            except ImportError as error:
                raise RuntimeError('GUI 설치 탭에서 압축 해제 도구를 준비하세요.') from error
            with tempfile.TemporaryDirectory(prefix='image-', dir=image_dir) as staging_dir:
                staging = Path(staging_dir)
                archive = staging / ARCHIVE_NAME
                emit('Downloading OS image')
                _download(archive, emit)
                emit('Verifying and extracting archive')
                _extract(py7zr, archive, staging)
                emit('Verifying extracted OS image')
                image = staging / IMAGE_NAME
                _verify_image(image)
                _publish(image, target)
        emit('OS image verified')
        return target
