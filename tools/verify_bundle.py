import argparse
import hashlib
import json
from pathlib import PurePosixPath
import zipfile


def verify(filename):
    with zipfile.ZipFile(filename) as archive:
        names = archive.namelist()
        if len(names) != len(set(names)):
            raise ValueError('Duplicate archive entries')
        manifest_name = 'robot-nav/deployment-manifest.json'
        manifest = json.loads(archive.read(manifest_name))
        if manifest.get('simulationOnly') is not True or manifest.get('hardwareEnabled') is not False:
            raise ValueError('Unexpected deployment mode')
        expected = {'robot-nav/' + name for name in manifest['files']} | {manifest_name}
        if set(names) != expected:
            raise ValueError('Unlisted files in archive')
        for name in names:
            path = PurePosixPath(name)
            if path.is_absolute() or '..' in path.parts or '\\' in name:
                raise ValueError('Unsafe archive path')
            if any(part.startswith('.') for part in path.parts) or name.endswith(('.token', '.pem', '.key')):
                raise ValueError('Private/runtime files forbidden')
        for name, digest in manifest['files'].items():
            if hashlib.sha256(archive.read('robot-nav/' + name)).hexdigest() != digest:
                raise ValueError('Checksum mismatch: ' + name)
        if archive.testzip() is not None:
            raise ValueError('ZIP CRC failure')
        print(f'PASS: {len(manifest["files"])} declared files, SHA256 and ZIP CRC valid; no hidden/runtime/token files.')
        print('Hashes detect corruption, not publisher authenticity; only use trusted transfers.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('archive')
    verify(parser.parse_args().archive)
