#!/usr/bin/env python3
"""Overlay runtime data into a disposable package staging directory (never user data)."""
import argparse
from pathlib import Path
import shutil

EXCLUDED = {'.git', '.github', 'tools', 'optional_dicts', '__pycache__',
            'README.md', 'qiwo_grammar.wanxiang.yaml', 'qiwo_platform.desktop.yaml'}
RETIRED_DIRS = {'cn_dicts_wb', 'cn_dicts_common', 'rime-frost'}
RETIRED_FILES = {'lua/t9_preedit.lua', 'en_dicts/cn_en_abc.txt',
                 'en_dicts/cn_en_double_pinyin.txt', 'en_dicts/cn_en_mspy.txt',
                 'en_dicts/cn_en_sogou.txt', 'en_dicts/cn_en_ziguang.txt'}


UNUSED_LUA = {"debuger.lua", "cold_word_drop", "calc_translator.lua"}


def remove(path):
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path)
    elif path.exists() or path.is_symlink():
        path.unlink()


def stage(source, target, desktop=True, license_name='LICENSE.rime-data.txt'):
    source, target = Path(source).resolve(), Path(target).resolve()
    if source == target or target in source.parents or source in target.parents:
        raise ValueError('source and staging directory must be separate trees')
    if (target / '.git').exists() or (target / 'installation.yaml').exists():
        raise ValueError('refusing a Git checkout or an installed user data directory')
    if not (source / 'rime_frost.schema.yaml').is_file():
        raise ValueError('missing source schema')
    target.mkdir(parents=True, exist_ok=True)
    for name in EXCLUDED | RETIRED_DIRS:
        remove(target / name)
    for pattern in ('*.schema.yaml', '*.dict.yaml'):
        for path in target.glob(pattern):
            if not (source / path.name).exists():
                remove(path)
    # Remove cell packs retained by an earlier, larger package while preserving
    # platform-specific OpenCC files and squirrel/weasel configuration.
    if (target / 'cn_dicts_cell').exists():
        for path in (target / 'cn_dicts_cell').glob('*.yaml'):
            if not (source / 'cn_dicts_cell' / path.name).exists():
                remove(path)
    for name in UNUSED_LUA:
        remove(target / "lua" / name)
    for name in RETIRED_FILES:
        remove(target / name)
    shutil.copytree(source, target, dirs_exist_ok=True,
                    ignore=lambda directory, names: [name for name in names
                        if (Path(directory) == source / "lua" and name in UNUSED_LUA)
                        or name in EXCLUDED or name.startswith('.git')
                        or name.endswith(('.pyc', '.pyo')) or name == '.DS_Store'])
    if desktop:
        shutil.copyfile(source / 'qiwo_platform.desktop.yaml', target / 'qiwo_platform.yaml')
    if license_name != 'LICENSE':
        shutil.copyfile(source / 'LICENSE', target / license_name)
        remove(target / 'LICENSE')
    return sorted(str(p.relative_to(target)) for p in target.rglob('*') if p.is_file())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('target', type=Path)
    parser.add_argument('--mobile', action='store_true')
    args = parser.parse_args()
    files = stage(args.source, args.target, desktop=not args.mobile)
    print(f'Staged {len(files)} runtime files into {args.target}')


if __name__ == '__main__':
    main()
