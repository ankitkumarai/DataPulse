"""Saved cleaning integration, immutable originals and adversarial download boundaries."""

import csv
import json
from collections.abc import Iterator
from io import BytesIO, StringIO
from pathlib import Path
from typing import cast
from unittest.mock import Mock
from uuid import UUID, uuid4
from zipfile import ZipFile

import pandas as pd
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook
from pandas.testing import assert_frame_equal

from backend.app.cleaning.export_models import CleaningExecutionResult
from backend.app.cleaning.export_service import CleanedExportService
from backend.app.cleaning.models import CleaningOutput
from backend.app.core.config import Settings


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    from backend.app.main import create_app

    with TestClient(create_app(Settings(data_dir=tmp_path))) as test_client:
        yield test_client


def service(client: TestClient) -> CleanedExportService:
    return cast(CleanedExportService, cast(FastAPI, client.app).state.cleaned_export_service)


def sample(extension: str) -> bytes:
    rows: list[list[object]] = [["record_id", "city", "amount", "review", "abstain"]]
    rows += [
        [
            f"ID-{i:03}",
            " café " if i % 2 else "south",
            i % 9 + 10,
            None if i < 10 else i % 7,
            None if i < 70 else i % 4,
        ]
        for i in range(100)
    ]
    rows.append(rows[-1].copy())
    if extension == "csv":
        out = StringIO(newline="")
        csv.writer(out, lineterminator="\n").writerows(rows)
        return out.getvalue().encode()
    book = Workbook()
    assert book.active is not None
    for row in rows:
        book.active.append(row)
    stream = BytesIO()
    book.save(stream)
    book.close()
    return stream.getvalue()


def upload(client: TestClient, extension: str = "csv", raw: bytes | None = None) -> str:
    response = client.post(
        "/datasets/upload",
        files={
            "file": (f"café.example.{extension}", raw if raw is not None else sample(extension))
        },
    )
    assert response.status_code == 201, response.text
    return str(response.json()["dataset_id"])


def prepare(client: TestClient, dataset_id: str) -> CleaningExecutionResult:
    status = client.get(f"/datasets/{dataset_id}/cleaned")
    assert status.status_code == 200, status.text
    response = client.post(
        f"/datasets/{dataset_id}/cleaned", json={"expected_plan_hash": status.json()["plan_hash"]}
    )
    assert response.status_code == 200, response.text
    return CleaningExecutionResult.model_validate(response.json())


@pytest.mark.parametrize("extension", ["csv", "xlsx"])
def test_roundtrip_both_formats_original_immutable_and_delete(
    client: TestClient, extension: str
) -> None:
    raw = sample(extension)
    dataset_id = upload(client, extension, raw)
    exports = service(client)
    uuid = UUID(dataset_id)
    stored = exports.datasets.get(uuid)
    metadata = stored.model_dump_json()
    original = exports.datasets.load_dataframe(uuid)
    snapshot = original.copy(deep=True)
    profile = client.get(f"/datasets/{dataset_id}/profile").json()
    plan = exports.decisions.plan(uuid)
    expected = exports.cleaning.clean(uuid, plan.to_execution_plan())
    result = prepare(client, dataset_id)
    assert result.status == "completed"
    assert result.result is not None and result.result.validation_result.passed
    assert result.result.persisted
    assert result.result.original_row_count == 101
    assert result.result.cleaned_row_count == 100
    assert result.result.rows_removed == 1
    assert tuple(a.operation_id for a in result.result.audit_log) == tuple(
        a.action_id for a in plan.actions
    )
    assert result.review_actions == len(plan.review_items)
    assert result.abstained_actions == len(plan.abstentions)
    assert result.actions_skipped == len(plan.review_items) + len(plan.abstentions)
    if extension == "xlsx":
        assert result.review_actions > 0 and result.abstained_actions > 0
    frame = expected.cleaned_dataframe
    assert frame["review"].tolist() == snapshot.drop_duplicates()["review"].tolist()
    assert frame["abstain"].tolist() == snapshot.drop_duplicates()["abstain"].tolist()
    for fmt in ("csv", "xlsx"):
        downloaded = client.get(
            f"/datasets/{dataset_id}/cleaned/download",
            params={"format": fmt, "execution_id": str(result.execution_id)},
        )
        assert downloaded.status_code == 200, downloaded.text
        assert downloaded.headers["cache-control"] == "no-store"
        assert downloaded.headers["x-content-type-options"] == "nosniff"
        assert (
            downloaded.headers["content-disposition"]
            == f'attachment; filename="caf__example_cleaned.{fmt}"'
        )
        if fmt == "csv":
            assert downloaded.headers["content-type"] == "text/csv; charset=utf-8"
            parsed = list(csv.reader(StringIO(downloaded.content.decode("utf-8"))))
            assert parsed[0] == list(frame.columns)
            assert len(parsed) == 101
            assert "café" in downloaded.content.decode()
        else:
            assert (
                downloaded.headers["content-type"]
                == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            )
            book = load_workbook(BytesIO(downloaded.content), data_only=False)
            assert book.sheetnames == ["Cleaned data"]
            assert book.active is not None
            assert book.active.max_column == len(frame.columns)
            assert book.active.max_row == 101
            assert list(next(book.active.values)) == list(frame.columns)
            assert all(
                c.data_type != "f" and c.hyperlink is None for row in book.active for c in row
            )
            book.close()
            with ZipFile(BytesIO(downloaded.content)) as archive:
                assert not any(
                    "vba" in name.lower() or "externalLink" in name for name in archive.namelist()
                )
        # Re-upload every produced format and profile it through real ingestion.
        reuploaded = upload(client, fmt, downloaded.content)
        reopened = exports.datasets.load_dataframe(UUID(reuploaded))
        assert list(reopened.columns) == list(frame.columns)
        assert reopened.shape == frame.shape
        normalized = frame.map(
            lambda value: (
                "" if value is None or (isinstance(value, float) and pd.isna(value)) else str(value)
            )
        )
        actual = reopened.map(lambda value: "" if value is None else str(value))
        assert actual.to_numpy().tolist() == normalized.to_numpy().tolist()
        assert client.get(f"/datasets/{reuploaded}/profile").status_code == 200
        assert client.delete(f"/datasets/{reuploaded}").status_code == 204
    assert stored.storage_path.read_bytes() == raw
    assert exports.datasets.get(uuid).model_dump_json() == metadata
    assert_frame_equal(original, snapshot)
    assert_frame_equal(exports.datasets.load_dataframe(uuid), snapshot)
    assert client.get(f"/datasets/{dataset_id}/profile").json() == profile
    assert str(stored.storage_path) not in result.model_dump_json()
    assert client.delete(f"/datasets/{dataset_id}").status_code == 204
    assert not stored.storage_path.parent.exists()
    assert (
        client.get(
            f"/datasets/{dataset_id}/cleaned/download",
            params={"format": "csv", "execution_id": str(result.execution_id)},
        ).status_code
        == 404
    )


def test_repeat_reuses_artifact_and_not_cleaning(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    dataset_id = upload(client)
    first = prepare(client, dataset_id)
    runner = Mock(side_effect=AssertionError("Must not clean twice"))
    monkeypatch.setattr(service(client).cleaning, "clean", runner)
    assert prepare(client, dataset_id) == first
    assert not runner.called
    assert client.get(f"/datasets/{dataset_id}/cleaned").json() == first.model_dump(mode="json")


def test_no_changes_is_success(client: TestClient) -> None:
    dataset_id = upload(client, raw=b"identifier\nID-001\nID-002\nID-003\n")
    result = prepare(client, dataset_id)
    assert result.result is not None and result.result.operations_applied == 0
    assert result.result.rows_removed == 0
    assert "No automatic cleaning changes were required." in result.warnings


def test_safe_numeric_and_categorical_imputation_reaches_download(client: TestClient) -> None:
    book = Workbook()
    assert book.active is not None
    book.active.append(["record_id", "amount", "category"])
    for i in range(21):
        book.active.append(
            [
                f"ID-{i:03}",
                None if i == 20 else i % 5,
                None if i == 20 else "north" if i < 15 else "south",
            ]
        )
    stream = BytesIO()
    book.save(stream)
    book.close()
    dataset_id = upload(client, "xlsx", stream.getvalue())
    execution = prepare(client, dataset_id)
    assert execution.result is not None
    audits = {audit.operation_type: audit for audit in execution.result.audit_log}
    assert audits["impute_numeric"].cells_changed == 1
    assert audits["impute_categorical"].cells_changed == 1
    response = client.get(
        f"/datasets/{dataset_id}/cleaned/download",
        params={"format": "xlsx", "execution_id": str(execution.execution_id)},
    )
    result = load_workbook(BytesIO(response.content))
    assert result.active is not None
    assert result.active["A22"].value == "ID-020"
    assert result.active["B22"].value == 2
    assert result.active["C22"].value == "north"
    result.close()


@pytest.mark.parametrize(
    "route",
    ["cleaned", "cleaned/download?format=csv&execution_id=00000000-0000-0000-0000-000000000000"],
)
def test_missing_dataset(client: TestClient, route: str) -> None:
    assert client.get(f"/datasets/{uuid4()}/{route}").status_code == 404


@pytest.mark.parametrize(
    "dataset_id", ["not-a-uuid", "..%5csecret", "%2e%2e%2fsecret", "C:%5cWindows"]
)
def test_invalid_dataset_id(client: TestClient, dataset_id: str) -> None:
    assert client.get(f"/datasets/{dataset_id}/cleaned").status_code in (404, 422)


@pytest.mark.parametrize(
    "extra",
    [
        {"operations": []},
        {"filename": "../../secret"},
        {"execution_id": str(uuid4())},
        {"path": "C:/secret"},
    ],
)
def test_forged_clean_requests(client: TestClient, extra: dict[str, object]) -> None:
    dataset_id = upload(client)
    assert (
        client.post(
            f"/datasets/{dataset_id}/cleaned", json={"expected_plan_hash": "0" * 64, **extra}
        ).status_code
        == 422
    )
    assert client.get(f"/datasets/{dataset_id}/cleaned").json()["status"] == "not_executed"


@pytest.mark.parametrize(
    "body", [None, {}, [], {"expected_plan_hash": "old"}, {"expected_plan_hash": 3}]
)
def test_malformed_request(client: TestClient, body: object) -> None:
    dataset_id = upload(client)
    assert client.post(f"/datasets/{dataset_id}/cleaned", json=body).status_code == 422


@pytest.mark.parametrize(
    "params",
    [
        {"format": "pdf"},
        {"format": "../csv"},
        {"format": "csv", "filename": "../secret"},
        {"format": "csv", "path": "C:/secret"},
        {"format": "csv", "execution_id": "../secret"},
    ],
)
def test_forged_download_requests(client: TestClient, params: dict[str, str]) -> None:
    dataset_id = upload(client)
    assert (
        client.get(
            f"/datasets/{dataset_id}/cleaned/download",
            params={"execution_id": str(uuid4()), **params},
        ).status_code
        == 422
    )


def test_missing_artifact_and_cross_dataset_identity(client: TestClient) -> None:
    first, second = upload(client), upload(client)
    assert (
        client.get(
            f"/datasets/{first}/cleaned/download",
            params={"format": "csv", "execution_id": str(uuid4())},
        ).status_code
        == 404
    )
    result = prepare(client, first)
    prepare(client, second)
    assert (
        client.get(
            f"/datasets/{second}/cleaned/download",
            params={"format": "csv", "execution_id": str(result.execution_id)},
        ).status_code
        == 409
    )


def test_stale_plan_blocks_download_and_old_request(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    dataset_id = upload(client)
    old = prepare(client, dataset_id)
    exports = service(client)
    plan = exports.decisions.plan(UUID(dataset_id))
    monkeypatch.setattr(
        exports.decisions,
        "plan",
        lambda _: plan.model_copy(update={"summary": "Changed policy evidence"}),
    )
    status = client.get(f"/datasets/{dataset_id}/cleaned").json()
    assert status["status"] == "stale"
    assert status["artifacts"] == [] and status["result"] is None
    assert (
        client.post(
            f"/datasets/{dataset_id}/cleaned", json={"expected_plan_hash": old.plan_hash}
        ).status_code
        == 409
    )
    assert (
        client.get(
            f"/datasets/{dataset_id}/cleaned/download",
            params={"format": "xlsx", "execution_id": str(old.execution_id)},
        ).status_code
        == 409
    )
    current = prepare(client, dataset_id)
    assert current.execution_id != old.execution_id
    assert current.result == old.result


@pytest.mark.parametrize("failure", ["serialize", "validation", "storage"])
def test_failures_do_not_publish_success(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    dataset_id = upload(client)
    exports = service(client)
    status = client.get(f"/datasets/{dataset_id}/cleaned").json()
    stored = exports.datasets.get(UUID(dataset_id))
    raw = stored.storage_path.read_bytes()
    if failure == "serialize":
        monkeypatch.setattr(
            "backend.app.cleaning.export_service.serialize",
            Mock(side_effect=RuntimeError("C:/secret")),
        )
    elif failure == "storage":
        monkeypatch.setattr(
            "backend.app.cleaning.export_service.os.replace", Mock(side_effect=OSError("C:/secret"))
        )
    else:
        output = exports.cleaning.clean(
            UUID(dataset_id), exports.decisions.plan(UUID(dataset_id)).to_execution_plan()
        )
        invalid = output.metadata.model_copy(
            update={
                "validation_result": output.metadata.validation_result.model_copy(
                    update={"passed": False}
                )
            }
        )
        monkeypatch.setattr(
            exports.cleaning,
            "clean",
            lambda *args: CleaningOutput(invalid, output.cleaned_dataframe),
        )
    response = client.post(
        f"/datasets/{dataset_id}/cleaned", json={"expected_plan_hash": status["plan_hash"]}
    )
    assert response.status_code in (422, 500)
    assert "C:/secret" not in response.text
    assert stored.storage_path.read_bytes() == raw
    assert not (stored.storage_path.parent / "cleaned.tmp").exists()
    status_after = client.get(f"/datasets/{dataset_id}/cleaned").json()
    assert status_after["status"] in ("failed", "not_executed")
    assert not status_after["artifacts"]
    assert (
        client.get(
            f"/datasets/{dataset_id}/cleaned/download",
            params={"format": "csv", "execution_id": status["execution_id"]},
        ).status_code
        == 404
    )


def test_corrupt_bundle_can_be_regenerated(client: TestClient) -> None:
    dataset_id = upload(client)
    first = prepare(client, dataset_id)
    path = service(client).datasets.get(UUID(dataset_id)).storage_path.parent / "cleaned.zip"
    path.write_bytes(b"broken zip")
    assert client.get(f"/datasets/{dataset_id}/cleaned").json()["status"] == "failed"
    second = prepare(client, dataset_id)
    assert second.plan_hash == first.plan_hash
    assert second.artifacts[0].sha256 == first.artifacts[0].sha256


def test_bounds_and_busy(client: TestClient) -> None:
    dataset_id = upload(client)
    exports = service(client)
    exports._slot.acquire()
    try:
        assert client.get(f"/datasets/{dataset_id}/cleaned").status_code == 429
    finally:
        exports._slot.release()
    exports.limits = (5, 100, 1000000, 20 * 1024 * 1024)
    assert client.get(f"/datasets/{dataset_id}/cleaned").status_code == 413


@pytest.mark.parametrize(
    "tamper",
    [
        "extra_file",
        "hash",
        "filename",
        "dataset",
        "execution",
        "status",
        "missing_csv",
        "invalid_manifest",
        "compression",
    ],
)
def test_tampered_artifacts_rejected(client: TestClient, tamper: str) -> None:
    from zipfile import ZIP_DEFLATED, ZIP_STORED

    dataset_id = upload(client)
    result = prepare(client, dataset_id)
    path = service(client).datasets.get(UUID(dataset_id)).storage_path.parent / "cleaned.zip"
    with ZipFile(path) as bundle:
        files = {name: bundle.read(name) for name in bundle.namelist()}
    manifest = json.loads(files["manifest.json"])
    if tamper == "extra_file":
        files["../secret"] = b"unrelated"
    elif tamper == "hash":
        files["cleaned.csv"] = b"edited data"
    elif tamper == "filename":
        manifest["artifacts"][0]["filename"] = "../../secret.csv"
    elif tamper == "dataset":
        manifest["dataset_id"] = str(uuid4())
    elif tamper == "execution":
        manifest["execution_id"] = str(uuid4())
    elif tamper == "status":
        manifest["status"] = "not_executed"
    elif tamper == "missing_csv":
        del files["cleaned.csv"]
    files["manifest.json"] = (
        b"not json" if tamper == "invalid_manifest" else json.dumps(manifest).encode()
    )
    with ZipFile(
        path, "w", compression=ZIP_DEFLATED if tamper == "compression" else ZIP_STORED
    ) as bundle:
        for name, content in files.items():
            bundle.writestr(name, content)
    response = client.get(
        f"/datasets/{dataset_id}/cleaned/download",
        params={"format": "csv", "execution_id": str(result.execution_id)},
    )
    assert response.status_code == 409
    assert "secret" not in response.text


def test_symlink_artifact_refused_without_touching_original(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    dataset_id = upload(client)
    exports = service(client)
    original = exports.datasets.get(UUID(dataset_id)).storage_path
    raw = original.read_bytes()
    actual = Path.is_symlink
    monkeypatch.setattr(Path, "is_symlink", lambda path: path.name == "cleaned.zip" or actual(path))
    assert client.get(f"/datasets/{dataset_id}/cleaned").status_code == 500
    assert client.delete(f"/datasets/{dataset_id}").status_code == 500
    assert original.read_bytes() == raw


def test_formula_text_and_filename_are_safe(client: TestClient) -> None:
    response = client.post(
        "/datasets/upload",
        files={"file": ('bad"name.csv', b"formula,value\n=1+1,001\n@SUM(A1),002\n")},
    )
    assert response.status_code == 201
    dataset_id = response.json()["dataset_id"]
    result = prepare(client, dataset_id)
    assert any("formula" in warning for warning in result.warnings)
    for fmt in ("csv", "xlsx"):
        response = client.get(
            f"/datasets/{dataset_id}/cleaned/download",
            params={"format": fmt, "execution_id": str(result.execution_id)},
        )
        assert response.status_code == 200
        assert (
            response.headers["content-disposition"]
            == f'attachment; filename="bad_22name_cleaned.{fmt}"'
        )
        if fmt == "csv":
            assert "=1+1" in response.text and "001" in response.text
        else:
            book = load_workbook(BytesIO(response.content))
            assert book.active is not None
            assert book.active["A2"].data_type == "s"
            assert book.active["A2"].value == "=1+1"
            assert book.active["B2"].value == "001"
            book.close()


def test_bundle_contains_no_paths_and_only_owned_members(client: TestClient) -> None:
    dataset_id = upload(client)
    result = prepare(client, dataset_id)
    directory = service(client).datasets.get(UUID(dataset_id)).storage_path.parent
    with ZipFile(directory / "cleaned.zip") as bundle:
        assert set(bundle.namelist()) == {"manifest.json", "cleaned.csv", "cleaned.xlsx"}
        manifest = json.loads(bundle.read("manifest.json"))
        assert manifest == result.model_dump(mode="json")
        assert "storage_path" not in json.dumps(manifest)
    # Lifecycle must never recursively erase unexpected user files.
    extra = directory / "unrelated.txt"
    extra.write_text("keep")
    assert client.delete(f"/datasets/{dataset_id}").status_code == 500
    assert extra.read_text() == "keep"
