import argparse
import hashlib
import json
from pathlib import Path
import zipfile

ROOT = Path(__file__).resolve().parents[1]
FILES = (
    'start-dual.sh', 'start-dual.cmd', 'web/package.json',
    'nav_client.py', 'requirements-nav-mcp.txt', 'config/navigation-api.json',
    'tools/nav_mcp.py', 'tools/configure_nav_mcp.py',
    'tools/start-dual.mjs', 'tools/dual-setup.mjs', 'tools/preflight.mjs', 'tools/verify_bundle.py',
    'web/dual-server.mjs', 'web/navigation-service.mjs', 'web/server.mjs',
    'web/public/dual.html', 'web/public/dual.js', 'web/public/dual.css', 'web/public/styles.css',
    'web/public/core/config.js', 'web/public/core/geometry.js',
    'web/public/core/planner.js', 'web/public/core/simulation.js',
    'nodes/m10_client.py', 'nodes/test_m10_client.py', 'nodes/README.md',
    'docs/dual-api.md', 'docs/dual-quickstart.md', 'docs/dual-deployment.md',
)


def build(root, output):
    entries = []
    for name in FILES:
        source = root / name
        if source.is_symlink() or not source.is_file() or not source.resolve().is_relative_to(root.resolve()):
            raise ValueError(f'Invalid or missing deployment file: {name}')
        entries.append((name, source.read_bytes()))
    manifest = {'version': 1, 'simulationOnly': True, 'hardwareEnabled': False,
                'files': {name: hashlib.sha256(data).hexdigest() for name, data in entries}}
    output.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output, 'x', compression=zipfile.ZIP_DEFLATED) as archive:
        for name, data in entries:
            archive.writestr('robot-nav/' + name, data)
        archive.writestr('robot-nav/deployment-manifest.json', json.dumps(manifest, indent=2))
    return manifest


def main():
    parser = argparse.ArgumentParser(description='Package only allowlisted simulation deployment files; never credentials or runtime data.')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    build(ROOT, args.output)
    print(f'Created {args.output}: {len(FILES)} source/document files plus SHA256 manifest; no credentials/runtime data.')


if __name__ == '__main__':
    main()
