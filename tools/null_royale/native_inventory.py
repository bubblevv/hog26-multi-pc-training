"""Inventory the supplied Android libraries without loading or running them."""
import hashlib
import io
import json
from pathlib import Path
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / 'output/hog_engine/null_royale_1228'
sys.path.insert(0, str(OUT / 'python_libs'))
from elftools.elf.elffile import ELFFile


def describe(data):
    elf = ELFFile(io.BytesIO(data))
    # Read the dynamic segment directly, even if section tables omit .dynsym.
    dynamic, = elf.iter_segments(type='PT_DYNAMIC')
    names = sorted(s.name for s in dynamic.iter_symbols()
                   if s['st_shndx'] != 'SHN_UNDEF' and s['st_info']['type'] == 'STT_FUNC'
                   and s['st_info']['bind'] in ('STB_GLOBAL', 'STB_WEAK')
                   and s['st_other']['visibility'] in ('STV_DEFAULT', 'STV_PROTECTED'))
    return dict(sha256=hashlib.sha256(data).hexdigest(), bytes=len(data),
                arch=elf['e_machine'], bits=elf.elfclass, kind=elf['e_type'],
                needed=[tag.needed for tag in dynamic.iter_tags('DT_NEEDED')],
                public_functions=names)


def main():
    apk = ROOT/'user-provided/nulls-royale.apk'
    with apk.open('rb') as f:
        digest = hashlib.file_digest(f, 'sha256').hexdigest()
    assert digest == json.loads((OUT/'source.json').read_bytes())['sha256']
    report = {}
    with zipfile.ZipFile(apk) as z:
        libs = {n for n in z.namelist() if n.startswith('lib/') and n.endswith('.so')}
        for name in sorted(libs):
            if not name.endswith(('/libg.so', '/libwildcat.so')):
                continue
            data = z.read(name)
            assert data == (OUT/'runtime_core'/name).read_bytes()
            row = describe(data)
            row['not_bundled_for_abi'] = [v for v in row['needed']
                                          if name.rsplit('/', 1)[0]+'/'+v not in libs]
            report[name] = row
            print(name, row['arch'], len(row['public_functions']), 'exports', row['sha256'])
    assert sum(k.endswith('/libg.so') for k in report) == 2
    payload = dict(apk_sha256=digest, packaged_libraries=sorted(libs), libraries=report,
                   scope='Static ELF dynamic symbols and dependencies only. No runtime or internal code attribution.')
    (OUT/'audit/native.json').write_text(json.dumps(payload, indent=2)+'\n', encoding='utf8')


if __name__ == '__main__':
    main()
