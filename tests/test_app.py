"""Dashboard start-up test using Streamlit's AppTest harness."""
import os

from streamlit.testing.v1 import AppTest


def test_dashboard_starts_and_renders(tmp_path, monkeypatch):
    monkeypatch.setenv("TARNWICK_DB_PATH", str(tmp_path / "app.db"))
    monkeypatch.setenv("TARNWICK_USE_LLM", "off")
    at = AppTest.from_file(os.path.join(os.path.dirname(__file__), "..", "app.py"), default_timeout=60)
    at.run()
    assert not at.exception
    assert any("dashboard" in t.value.lower() for t in at.title)
    # load demo data via the sidebar button and re-render
    next(b for b in at.sidebar.button if "demo" in b.label.lower()).click().run()
    assert not at.exception
    labels = [m.label for m in at.metric]
    assert "Genuine sales enquiries" in labels and "Drafts awaiting approval" in labels


def test_all_pages_render(tmp_path, monkeypatch):
    monkeypatch.setenv("TARNWICK_DB_PATH", str(tmp_path / "app2.db"))
    monkeypatch.setenv("TARNWICK_USE_LLM", "off")
    at = AppTest.from_file(os.path.join(os.path.dirname(__file__), "..", "app.py"), default_timeout=60)
    at.run()
    next(b for b in at.sidebar.button if "demo" in b.label.lower()).click().run()
    for page in ["Inbox", "New enquiry", "Enquiry management", "Human review", "Email drafts", "Reports",
                 "Customers & leads (mock JMS)", "Settings & rules", "Dashboard"]:
        at.sidebar.radio(key="page").set_value(page).run()
        assert not at.exception, page


def test_inbox_processes_mailbox_message(tmp_path, monkeypatch):
    monkeypatch.setenv("TARNWICK_DB_PATH", str(tmp_path / "app3.db"))
    monkeypatch.setenv("TARNWICK_USE_LLM", "off")
    at = AppTest.from_file(os.path.join(os.path.dirname(__file__), "..", "app.py"), default_timeout=60)
    at.run()
    at.sidebar.radio(key="page").set_value("Inbox").run()
    next(b for b in at.button if b.label == "Check mailbox (mock)").click().run()
    procs = [b for b in at.button if b.label == "Process this message"]
    assert len(procs) == 3
    procs[0].click().run()
    assert not at.exception
    assert any("Processed as" in s.value for s in at.success)
