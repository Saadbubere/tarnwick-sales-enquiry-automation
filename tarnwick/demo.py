"""Demo loader: seeds the mock job-management system and processes the sample inbox."""
from __future__ import annotations

import random
from datetime import timedelta

from .pipeline import Pipeline
from .sample_data import JMS_CUSTOMERS, build_mixed_inbox, build_other_channels


def load_demo(pipeline: Pipeline, reset: bool = True, seed: int = 7) -> dict[str, int]:
    """Process 60 mixed emails + website forms + phone notes.

    Processing time is simulated as the message receipt time plus a 1-5 minute
    polling delay (the intended production polling interval is 5 minutes).
    """
    if reset:
        pipeline.db.reset()
    pipeline.jms.seed(JMS_CUSTOMERS)
    rnd = random.Random(seed)
    msgs = sorted(build_mixed_inbox(seed=seed) + build_other_channels(), key=lambda m: m.received_at)
    counts: dict[str, int] = {}
    for m in msgs:
        enq = pipeline.process(m, now=m.received_at + timedelta(minutes=rnd.randint(1, 5)))
        counts[enq.classification.category.value] = counts.get(enq.classification.category.value, 0) + 1
    return counts
