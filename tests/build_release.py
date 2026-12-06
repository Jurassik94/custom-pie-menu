"""Build the installable extension ZIP (Blender 4.2+); run with Python 3.11+ or Blender Python."""
from pathlib import Path
import ast
import hashlib
import sys
import tomllib
import zipfile

root = Path(__file__).resolve().parents[1]
# Delivered archives are frozen: a rebuilt one must get a new version number.
# (Only checked where they exist; the GitHub repository keeps them as release assets.)
FROZEN = {
    'CustomPieMenu-1.0.0.zip': 'a447ec16d7d1da710c69a985b4a169a249035efc9cc5f6a9a8bb302619bf16ab',
    'CustomPieMenu-1.1.0.zip': '984374a2bd567c7746e299f23de63893dc80c6dd6db3af514ba40119a8314c1b',
    'CustomPieMenu-1.2.0.zip': 'd5474d7587167d165b735486934d13dd5bd985e5b6db411689496420b7eaf86d',
    'CustomPieMenu-1.3.0.zip': 'd2d02011040ae166091bf46a3af9bfddca0efeb11e09def5b587623b2623b476',
    'CustomPieMenu-1.3.1.zip': '01bce8b48322a6b3b85d67545becd66eae0686673f21b2ff07e8300b488d1111',
    'CustomPieMenu-1.3.2.zip': '15dc2bbf940c0e5a94ebc57072499b80279d17d38356be5e9277597159ba7e4e',
    'CustomPieMenu-1.4.0.zip': '65629bb80e9669cd3174351fa02dafbf760a2b48b85fc5d6f25b5ff64c975772',
}
for name, digest in FROZEN.items():
    if (root / name).exists():
        assert hashlib.sha256((root / name).read_bytes()).hexdigest() == digest, 'Delivered ' + name + ' must remain unchanged'
source = root / 'custom_pie_menu' / '__init__.py'
tree = ast.parse(source.read_text(encoding='utf-8'))
info = next(ast.literal_eval(n.value) for n in tree.body if isinstance(n, ast.Assign)
            and any(isinstance(t, ast.Name) and t.id == 'bl_info' for t in n.targets))
version = '.'.join(map(str, info['version']))
manifest = tomllib.loads((root / 'custom_pie_menu' / 'blender_manifest.toml').read_text(encoding='utf-8'))
assert manifest['version'] == version, 'blender_manifest.toml and bl_info versions differ'
assert manifest['maintainer'] == info['author'] == 'Jurij'
# 1.4+ is a Blender extension: its files sit at the archive root, next to the manifest.
# Blender 4.2+ installs it with Install from Disk, drag and drop or --command extension install-file.
import argparse
import json
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('output_dir', nargs='?', default=str(root))
parser.add_argument('--index-url', default='', help='Also write index.json (a Blender extensions repository) '
                    'whose archive_url is this URL, e.g. https://github.com/Jurassik94/custom-pie-menu/releases/download/v1.4.0/')
parser.add_argument('--latest-copy', action='store_true',
                    help='Also write CustomPieMenu.zip, the stable "latest" download name used by the installers')
args = parser.parse_args()
output_dir = Path(args.output_dir)
output_dir.mkdir(parents=True, exist_ok=True)
archive = output_dir / ('CustomPieMenu-' + version + '.zip')
assert archive.name not in FROZEN, 'Bump the version: ' + archive.name + ' was already delivered'
with zipfile.ZipFile(archive, 'w', compression=zipfile.ZIP_DEFLATED) as output:
    for path in sorted((root / 'custom_pie_menu').rglob('*')):
        if path.is_file() and '__pycache__' not in path.parts and path.suffix != '.pyc':
            if path.suffix == '.py':
                ast.parse(path.read_text(encoding='utf-8'))
            output.write(path, path.relative_to(root / 'custom_pie_menu').as_posix())
    for extra in ('README.md', 'README_RU.md', 'LICENSE'):
        if (root / extra).is_file():
            output.write(root / extra, extra)
with zipfile.ZipFile(archive) as output:
    assert output.testzip() is None
    assert {'__init__.py', 'blender_manifest.toml'} <= set(output.namelist())
if args.latest_copy:
    (output_dir / 'CustomPieMenu.zip').write_bytes(archive.read_bytes())
if args.index_url:
    # Same listing as `blender --command extension server-generate`, with an absolute URL:
    # GitHub serves release files through redirects, so relative URLs would not resolve.
    entry = {key: manifest[key] for key in ('schema_version', 'id', 'name', 'tagline', 'version', 'type',
                                             'maintainer', 'license', 'blender_version_min', 'website',
                                             'permissions', 'tags') if key in manifest}
    entry.update(archive_url=args.index_url.rstrip('/') + '/' + archive.name, archive_size=archive.stat().st_size,
                 archive_hash='sha256:' + hashlib.sha256(archive.read_bytes()).hexdigest())
    (output_dir / 'index.json').write_text(json.dumps({'version': 'v1', 'blocklist': [], 'data': [entry]}, indent=2),
                                           encoding='utf-8')
print('Release:', archive)
print('SHA256:', hashlib.sha256(archive.read_bytes()).hexdigest())
