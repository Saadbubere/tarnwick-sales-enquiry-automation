import os
from pathlib import Path

import pytest

os.environ["TARNWICK_USE_LLM"] = "off"  # tests always exercise the deterministic engine

from tarnwick.config import get_settings, load_routing_config  # noqa: E402
from tarnwick.db import Database  # noqa: E402
from tarnwick.models import Channel, InboundMessage  # noqa: E402
from tarnwick.pipeline import Pipeline  # noqa: E402
from tarnwick.sample_data import JMS_CUSTOMERS  # noqa: E402


@pytest.fixture
def cfg():
    return load_routing_config()


@pytest.fixture
def db(tmp_path: Path) -> Database:
    return Database(tmp_path / "test.db")


@pytest.fixture
def pipe(db, cfg) -> Pipeline:
    p = Pipeline(db, cfg, get_settings())
    p.jms.seed(JMS_CUSTOMERS)
    return p


def email(body: str, subject: str = "Enquiry", sender: str = "a.person@newco-example.co.uk",
          name: str = "Alex Person", attachments=None) -> InboundMessage:
    return InboundMessage(channel=Channel.EMAIL, sender_email=sender, sender_name=name, subject=subject,
                          body=body, attachments=attachments or [])
