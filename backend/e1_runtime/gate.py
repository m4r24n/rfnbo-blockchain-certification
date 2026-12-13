"""Read-only E1 dataset and validation gate for the research FastAPI prototype.

Only the 350 controlled synthetic research cases are supported; this is NOT an
accredited RFNBO eligibility or independent PPA evidence verification service.
"""
from __future__ import annotations

import csv
import hashlib
import json
from collections import defaultdict
from functools import lru_cache
from pathlib import Path

from . import e1_final_engine as model

HERE = Path(__file__).resolve().parent
FILES = ('batches_e1.csv', 'hourly_operations_e1.csv')


def _read(path: Path):
    with path.open(newline='', encoding='utf-8-sig') as f:
        return list(csv.DictReader(f))


@lru_cache(maxsize=1)
def _frozen_inputs():
    manifest = json.loads((HERE / 'e1_input_hashes.json').read_text(encoding='utf-8'))
    for filename in FILES:
        digest = hashlib.sha256((HERE / filename).read_bytes()).hexdigest()
        if digest != manifest[filename]:
            raise ValueError(f'E1 source integrity failed for {filename}')

    inputs = _read(HERE / 'batches_e1.csv')
    hourly = _read(HERE / 'hourly_operations_e1.csv')
    by_id = {}
    for b in inputs:
        batch_id = b['batch_id']
        if batch_id in by_id:
            raise ValueError(f'E1 duplicate batch ID: {batch_id}')
        by_id[batch_id] = b
    if len(by_id) != 350:
        raise ValueError(f'Expected frozen 350-batch E1 experiment, found {len(by_id)}')

    by_hours = defaultdict(list)
    for h in hourly:
        if h['batch_id'] not in by_id:
            raise ValueError(f'Orphan hourly E1 record: {h["batch_id"]}')
        by_hours[h['batch_id']].append(h)
    if set(by_id) != set(by_hours):
        raise ValueError('Hourly E1 data missing for one or more batches')

    # Prevent re-use of the same modelled installation output in two batch claims.
    used = set()
    for batch_id, b in by_id.items():
        for h in by_hours[batch_id]:
            claim = (b['renewable_installation_id'], h['renewable_supply_timestamp_utc'])
            if claim in used:
                raise ValueError(f'Duplicated E1 renewable asset/time allocation: {claim}')
            used.add(claim)
    return by_id, by_hours


def list_batches():
    by_id, _ = _frozen_inputs()
    return [dict(b) for b in by_id.values()]


def get_batch(batch_id: str):
    batches, _ = _frozen_inputs()
    b = batches.get(batch_id)
    return dict(b) if b is not None else None


def evaluate(batch_id: str):
    batches, hourly = _frozen_inputs()
    b = batches.get(batch_id)
    if b is None:
        return None
    # Recompute from raw input and hourly evidence every time; no stored label.
    return model.assess(b, hourly[batch_id])


def validate_all():
    """Fail startup if even one batch cannot be re-evaluated."""
    return {b['batch_id']: evaluate(b['batch_id']) for b in list_batches()}
