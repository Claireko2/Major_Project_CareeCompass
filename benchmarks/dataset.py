import hashlib
import json
from pathlib import Path
from .models import Document

ROOT = Path(__file__).resolve().parent / 'datasets'


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def list_versions() -> list[str]:
    return sorted(p.name for p in ROOT.iterdir() if p.is_dir() and (p / 'manifest.json').is_file())


def load_suite(version: str) -> list[Document]:
    if version not in list_versions():
        raise ValueError('Unknown benchmark version')
    folder = ROOT / version
    manifest = json.loads((folder / 'manifest.json').read_text(encoding='utf-8'))
    if manifest['version'] != version:
        raise ValueError('Manifest version must match directory')
    docs = []
    for entry in manifest['documents']:
        # Only simple filenames inside a version folder are allowed.
        for k in ('text', 'annotations'):
            if Path(entry[k]).name != entry[k]:
                raise ValueError('Manifest filenames must not contain paths')
        # Canonical LF text keeps fixture hashes stable across Windows Git checkouts.
        text = (folder / entry['text']).read_bytes().decode('utf-8-sig').replace('\r\n', '\n').replace('\r', '\n')
        raw = text.encode('utf-8')
        gold_raw = (folder / entry['annotations']).read_bytes().decode('utf-8-sig').replace('\r\n', '\n').replace('\r', '\n').encode('utf-8')
        gold = json.loads(gold_raw)
        if gold['document_id'] != entry['id'] or gold['text_sha256'] != digest(raw):
            raise ValueError(f"Annotation/document mismatch: {entry['id']}. Review annotations before updating hash.")
        if entry['kind'] not in {'resume', 'job'}:
            raise ValueError('Unsupported document kind')
        lines = text.splitlines()
        seen = set()
        for row in gold['lines']:
            n = row['line']
            if not isinstance(n, int) or not 1 <= n <= len(lines) or n in seen:
                raise ValueError(f"Invalid or duplicate annotation line: {n}")
            seen.add(n)
            if lines[n-1] != row['text']:
                raise ValueError(f"Annotation text mismatch at line {n}")
            if row.get('exclude_all') and row.get('expected'):
                raise ValueError(f'Excluded line {n} cannot have positive targets')
            identities = [t['name'].strip().casefold() for t in row.get('expected', [])]
            if any(not t for t in identities) or len(identities) != len(set(identities)):
                raise ValueError(f'Invalid or duplicate target at line {n}')
        docs.append(Document(entry['id'], entry['kind'], text, gold, digest(raw), digest(gold_raw)))
    if len({d.id for d in docs}) != len(docs):
        raise ValueError('Duplicate document IDs')
    return docs
