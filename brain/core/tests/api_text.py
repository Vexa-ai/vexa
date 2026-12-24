"""The API's source by folder, for a test that runs the very statement the API runs: api_text("records", "request") is the text of
every file of core/api/records and core/api/request, one after another."""
import os

API = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "api")


def api_text(*folders):
    files = [os.path.join(API, folder, name) for folder in folders for name in sorted(os.listdir(os.path.join(API, folder))) if name.endswith(".py")]
    return "\n".join(open(path, encoding="utf-8").read() for path in files)
