"""Read the gallery work projection without adding application-only test APIs."""

from app.plugin import store


def gallery_items():
    with store.connect() as conn:
        return conn.execute("SELECT * FROM work_items WHERE workflow='gallery'").fetchall()
