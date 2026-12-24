"""The Limits record a fresh install writes at operator:limits (core/sql/first-operator.sql), for the tests that run the worker or the API
over a database or stand-ins that no install made. Read from the install's own file, so a test runs under the limits a new brain has."""
import json, os

BOOTSTRAP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "core", "sql", "first-operator.sql")


def limits_text():
    """the record's body, byte for byte as the install writes it"""
    with open(BOOTSTRAP, encoding="utf-8") as f: return f.read().split("$limits$")[1]


def limits_record():
    """the record's body, parsed; a new object each time, so a test may change its own"""
    return json.loads(limits_text())
