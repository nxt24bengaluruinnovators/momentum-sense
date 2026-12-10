"""Shared fixtures. `box` runs every test that uses it twice: once on the local JSON store and once on a DynamoDB
table mocked by moto, because three review passes found bugs that only the DynamoDB backend had.
moto and boto3 are test-only dependencies; if they are not installed the DynamoDB runs are skipped, not failed."""
import os, sys
from pathlib import Path
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
import run_offer as ro, tools  # noqa: E402
from state import State  # noqa: E402

TABLE = "momentum-sense-test"


@pytest.fixture(params=["json", "dynamodb"])
def box(request, tmp_path, monkeypatch):
    monkeypatch.delenv("MS_MEMORY_ID", raising=False)            # lessons never reach a real Memory resource from a test
    if request.param == "json":
        new_state = lambda: State(tmp_path)
        b = tools.Toolbox(ro.Context(use_model=False), new_state())
        b.new_state, b.backend = new_state, "json"
        yield b
        return
    moto = pytest.importorskip("moto")
    boto3 = pytest.importorskip("boto3")
    for k, v in {"AWS_ACCESS_KEY_ID": "test", "AWS_SECRET_ACCESS_KEY": "test", "AWS_SESSION_TOKEN": "test",
                 "AWS_DEFAULT_REGION": "us-west-2", "MS_TABLE": TABLE}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("AWS_PROFILE", raising=False)
    with moto.mock_aws():
        boto3.client("dynamodb").create_table(
            TableName=TABLE, BillingMode="PAY_PER_REQUEST",
            KeySchema=[{"AttributeName": "pk", "KeyType": "HASH"}, {"AttributeName": "sk", "KeyType": "RANGE"}],
            AttributeDefinitions=[{"AttributeName": "pk", "AttributeType": "S"}, {"AttributeName": "sk", "AttributeType": "S"}])
        b = tools.Toolbox(ro.Context(use_model=False), State())
        b.new_state, b.backend = State, "dynamodb"
        yield b
