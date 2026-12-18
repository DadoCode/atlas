"""Fail-closed checks on the public Atlas software source and future update assets."""
from pathlib import Path
import re
root = Path(__file__).resolve().parents[1]
required = [root/'Sources/Atlas.swift', root/'Resources/Atlas.html', root/'Resources/start.py', root/'Resources/Atlas.icns']
for p in required:
    assert p.is_file(), f'Missing release file: {p}'
for p in root.rglob('*'):
    if not p.is_file() or any(d in p.parts for d in ('__pycache__','.git','dist','build')): continue
    relative = p.relative_to(root)
    text = str(relative).lower()
    assert not any(bad in text for bad in ('workspace.json','.sqlite','.db','.env','.pem','.p12','.p8','backup','personal-starter','signing-secret','private-key')), f'Private file in source: {relative}'
html=(root/'Resources/Atlas.html').read_text(encoding='utf-8')
for forbidden in ('magnusdado', 'dadothegk','nasrallah','khomeini','khamenei','ibrahim aqil','mohamad abadi','jeddah','beirut','juventus','barcelona','bns real estate'):
    assert forbidden not in html.lower(), f'User-specific content in public interface: {forbidden}'
assert 'window.ATLAS_LOCAL_DATA' in html
print('Public-source scan passed (not a substitute for manual review).')