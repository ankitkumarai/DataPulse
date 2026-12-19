"""Ingestion contracts, source preservation, resource limits, and safe storage."""

from collections.abc import Iterator, Sequence
from datetime import datetime
from io import BytesIO
from pathlib import Path
from typing import cast
from uuid import UUID, uuid4
from zipfile import ZIP_DEFLATED, ZipFile

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from openpyxl import Workbook
from pandas.testing import assert_frame_equal

from backend.app.core.config import Settings
from backend.app.ingestion.errors import IngestionError
from backend.app.ingestion.registry import InMemoryDatasetRegistry
from backend.app.ingestion.service import CHUNK_SIZE, DatasetService
from backend.app.ingestion.validators import validate_columns

type CellValue = str | int | float | bool | datetime | None


def workbook_bytes(rows: Sequence[Sequence[CellValue]], *, empty_first: bool = False) -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    assert sheet is not None
    sheet.title = "Data"
    if empty_first:
        sheet.title = "Empty"
        sheet = workbook.create_sheet("Data")
    for row in rows:
        sheet.append(list(row))
    output = BytesIO()
    workbook.save(output)
    workbook.close()
    return output.getvalue()


@pytest.fixture
def service(tmp_path: Path) -> DatasetService:
    return DatasetService(
        Settings(data_dir=tmp_path, max_upload_size_mb=1), InMemoryDatasetRegistry()
    )


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    from backend.app.main import create_app

    with TestClient(create_app(Settings(data_dir=tmp_path, max_upload_size_mb=1))) as client:
        yield client


def test_csv_preserves_values_rows_and_original(service: DatasetService) -> None:
    raw = (
        b'\xef\xbb\xbfid,label,value\r\n001,NA,1.00\r\n001,NA,1.00\r\n,,\r\n\r\n002,"a\nb", x \r\n'
    )
    dataset = service.ingest(BytesIO(raw), "sales.csv")
    assert dataset.row_count == 5
    assert dataset.columns == ("id", "label", "value")
    assert dataset.file_size_bytes == len(raw)
    assert dataset.created_at.utcoffset() is not None
    assert dataset.storage_path.read_bytes() == raw
    frame = service.load_dataframe(dataset.dataset_id)
    assert frame.values.tolist() == [
        ["001", "NA", "1.00"],
        ["001", "NA", "1.00"],
        ["", "", ""],
        ["", "", ""],
        ["002", "a\nb", " x "],
    ]
    assert_frame_equal(frame, service.load_dataframe(dataset.dataset_id))
    frame.iloc[0, 0] = "changed"
    assert service.load_dataframe(dataset.dataset_id).iloc[0, 0] == "001"
    assert dataset.storage_path.read_bytes() == raw


def test_excel_preserves_native_values_and_selects_sheet(service: DatasetService) -> None:
    raw = workbook_bytes(
        [
            ["id", "value", "formula", "date"],
            ["001", 1.25, "=1+1", datetime(2025, 1, 2)],
            [None, None, None, None],
            ["002", "NA", None, None],
        ],
        empty_first=True,
    )
    dataset = service.ingest(BytesIO(raw), "sales.xlsx")
    assert dataset.selected_sheet == "Data"
    assert dataset.row_count == 3
    assert dataset.column_count == 4
    frame = service.load_dataframe(dataset.dataset_id)
    assert frame.values.tolist() == [
        ["001", 1.25, "=1+1", datetime(2025, 1, 2)],
        [None, None, None, None],
        ["002", "NA", None, None],
    ]
    assert dataset.storage_path.read_bytes() == raw


@pytest.mark.parametrize("extension", ["pdf", "json", "txt", "parquet", "exe", "zip", "xls"])
def test_unsupported_format(service: DatasetService, extension: str) -> None:
    with pytest.raises(IngestionError) as caught:
        service.ingest(BytesIO(b"a\n1\n"), "file." + extension)
    assert caught.value.status_code == 415
    assert service.list() == []
    assert not service.upload_root.exists()


@pytest.mark.parametrize(
    ("raw", "code"),
    [
        (b"", "empty_dataset"),
        (b"\xef\xbb\xbf", "empty_dataset"),
        (b"\n", "invalid_columns"),
        (b"a,b\n", "empty_dataset"),
        (b"a,a\n1,2\n", "invalid_columns"),
        (b"a,\n1,2\n", "invalid_columns"),
        (b"a,  \n1,2\n", "invalid_columns"),
        (b"a,b\n1,2,3\n", "malformed_csv"),
        (b"a,b\n1\n", "malformed_csv"),
        (b'a,b\n1,"unterminated', "malformed_csv"),
        (b"a\n\xff\n", "invalid_encoding"),
    ],
)
def test_invalid_csv_cleanup(service: DatasetService, raw: bytes, code: str) -> None:
    with pytest.raises(IngestionError) as caught:
        service.ingest(BytesIO(raw), "bad.csv")
    assert caught.value.code == code
    assert service.list() == []
    assert list(service.upload_root.iterdir()) == []


@pytest.mark.parametrize(
    ("rows", "code"),
    [
        ([], "empty_dataset"),
        ([[None, None]], "empty_dataset"),
        ([["a", "b"]], "empty_dataset"),
        ([["a", "a"], [1, 2]], "invalid_columns"),
        ([["a", None], [1, 2]], "invalid_columns"),
        ([["a", "  "], [1, 2]], "invalid_columns"),
        ([["a", 42], [1, 2]], "invalid_columns"),
    ],
)
def test_invalid_excel_structure(
    service: DatasetService, rows: list[list[CellValue]], code: str
) -> None:
    with pytest.raises(IngestionError) as caught:
        service.ingest(BytesIO(workbook_bytes(rows)), "bad.xlsx")
    assert caught.value.code == code
    assert service.list() == []
    assert list(service.upload_root.iterdir()) == []


@pytest.mark.parametrize("raw", [b"not an excel file", b"PK\x03\x04truncated"])
def test_malformed_excel(service: DatasetService, raw: bytes) -> None:
    with pytest.raises(IngestionError, match="could not be parsed"):
        service.ingest(BytesIO(raw), "bad.xlsx")
    assert list(service.upload_root.iterdir()) == []


def test_workbook_without_worksheets(service: DatasetService) -> None:
    raw = workbook_bytes([["a"], ["1"]])
    output = BytesIO()
    with ZipFile(BytesIO(raw)) as source, ZipFile(output, "w", ZIP_DEFLATED) as target:
        for item in source.infolist():
            if item.filename != "xl/worksheets/sheet1.xml":
                target.writestr(item, source.read(item.filename))
    with pytest.raises(IngestionError, match="no non-empty worksheet"):
        service.ingest(BytesIO(output.getvalue()), "no-sheets.xlsx")


def test_malformed_workbook_xml_is_closed_and_removed(service: DatasetService) -> None:
    raw = workbook_bytes([["a"], ["1"]])
    output = BytesIO()
    with ZipFile(BytesIO(raw)) as source, ZipFile(output, "w", ZIP_DEFLATED) as target:
        for item in source.infolist():
            content = (
                b"<broken" if item.filename == "xl/workbook.xml" else source.read(item.filename)
            )
            target.writestr(item, content)
    with pytest.raises(IngestionError) as caught:
        service.ingest(BytesIO(output.getvalue()), "broken.xlsx")
    assert caught.value.code == "malformed_excel"
    assert list(service.upload_root.iterdir()) == []


@pytest.mark.parametrize("headers_only", [False, True])
def test_first_nonempty_sheet_determines_result(
    service: DatasetService, headers_only: bool
) -> None:
    workbook = Workbook()
    first = workbook.active
    assert first is not None
    first.title = "First"
    first.append(["a"])
    if not headers_only:
        first.append(["one"])
    second = workbook.create_sheet("Second")
    second.append(["b"])
    second.append(["two"])
    output = BytesIO()
    workbook.save(output)
    workbook.close()
    output.seek(0)
    if headers_only:
        with pytest.raises(IngestionError, match="at least one data row"):
            service.ingest(output, "sheets.xlsx")
    else:
        dataset = service.ingest(output, "sheets.xlsx")
        assert dataset.selected_sheet == "First"
        assert dataset.columns == ("a",)
        assert service.load_dataframe(dataset.dataset_id).values.tolist() == [["one"]]


def test_zero_columns() -> None:
    with pytest.raises(IngestionError, match="at least one column"):
        validate_columns([])


def test_size_limit_is_bounded_and_cleans_up(service: DatasetService) -> None:
    class BoundedReader(BytesIO):
        def read(self, size: int | None = -1) -> bytes:
            assert size is not None and 0 < size <= CHUNK_SIZE
            return super().read(size)

    source = BoundedReader(b"a" * (2 * 1024 * 1024))
    with pytest.raises(IngestionError) as caught:
        service.ingest(source, "large.csv")
    assert caught.value.status_code == 413
    assert source.tell() == 1024 * 1024 + 1
    assert list(service.upload_root.iterdir()) == []
    assert service.list() == []


def test_exact_size_limit_is_allowed(service: DatasetService) -> None:
    raw = b"a\n" + b"x\n" * ((1024 * 1024 - 2) // 2)
    dataset = service.ingest(BytesIO(raw), "boundary.csv")
    assert dataset.file_size_bytes == 1024 * 1024


@pytest.mark.parametrize(
    "filename", ["../../outside.csv", "..\\..\\outside.csv", "/outside.csv", "C:\\outside.csv"]
)
def test_untrusted_filename_is_metadata_only(service: DatasetService, filename: str) -> None:
    dataset = service.ingest(BytesIO(b"a\n1\n"), filename)
    assert dataset.original_filename == filename
    assert dataset.storage_path == service.upload_root / str(dataset.dataset_id) / "original.csv"
    assert dataset.storage_path.resolve().is_relative_to(service.upload_root)
    service.delete(dataset.dataset_id)
    assert not dataset.storage_path.exists()


def test_identical_filenames_have_unique_ids(service: DatasetService) -> None:
    first = service.ingest(BytesIO(b"a\n1\n"), "sales.csv")
    second = service.ingest(BytesIO(b"a\n1\n"), "sales.csv")
    assert first.dataset_id != second.dataset_id
    assert first.storage_path != second.storage_path


def test_registry_operations(service: DatasetService) -> None:
    dataset = service.ingest(BytesIO(b"a\n1\n"), "a.csv")
    registry = InMemoryDatasetRegistry()
    registry.register(dataset)
    assert registry.get(dataset.dataset_id) == dataset
    assert registry.list() == [dataset]
    with pytest.raises(IngestionError, match="already registered"):
        registry.register(dataset)
    registry.delete(dataset.dataset_id)
    assert registry.list() == []
    for operation in (registry.get, registry.delete):
        with pytest.raises(IngestionError) as caught:
            operation(dataset.dataset_id)
        assert caught.value.status_code == 404


def test_restart_restores_registered_dataset(service: DatasetService) -> None:
    dataset = service.ingest(BytesIO(b"a\n1\n"), "a.csv")
    restarted = DatasetService(
        Settings(data_dir=service.upload_root.parent), InMemoryDatasetRegistry()
    )
    assert restarted.list() == [dataset]
    assert restarted.load_dataframe(dataset.dataset_id).values.tolist() == [["1"]]
    assert dataset.storage_path.exists()


def test_restart_ignores_corrupt_metadata(service: DatasetService) -> None:
    dataset = service.ingest(BytesIO(b"a\n1\n"), "a.csv")
    (dataset.storage_path.parent / "metadata.json").write_text("not-json", encoding="utf-8")
    restarted = DatasetService(
        Settings(data_dir=service.upload_root.parent), InMemoryDatasetRegistry()
    )
    assert restarted.list() == []
    assert dataset.storage_path.exists()


def test_delete_rejects_forged_storage_path(tmp_path: Path) -> None:
    registry = InMemoryDatasetRegistry()
    service = DatasetService(Settings(data_dir=tmp_path / "data"), registry)
    dataset = service.ingest(BytesIO(b"a\n1\n"), "a.csv")
    outside = tmp_path / "outside.csv"
    outside.write_bytes(b"keep me")
    registry.delete(dataset.dataset_id)
    registry.register(dataset.model_copy(update={"storage_path": outside}))
    with pytest.raises(IngestionError, match="storage location"):
        service.delete(dataset.dataset_id)
    assert outside.read_bytes() == b"keep me"
    assert dataset.storage_path.exists()


def test_delete_rejects_redirected_path(
    service: DatasetService, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    dataset = service.ingest(BytesIO(b"a\n1\n"), "a.csv")
    original_resolve = Path.resolve

    def redirected_resolve(path: Path, strict: bool = False) -> Path:
        if path == dataset.storage_path.parent:
            return tmp_path / "outside"
        return original_resolve(path, strict=strict)

    monkeypatch.setattr(Path, "resolve", redirected_resolve)
    with pytest.raises(IngestionError, match="Unsafe dataset storage"):
        service.delete(dataset.dataset_id)
    assert dataset.storage_path.exists()


def test_delete_does_not_remove_unexpected_files(service: DatasetService) -> None:
    dataset = service.ingest(BytesIO(b"a\n1\n"), "a.csv")
    unexpected = dataset.storage_path.parent / "keep.txt"
    unexpected.write_text("keep", encoding="utf-8")
    with pytest.raises(IngestionError, match="could not be deleted"):
        service.delete(dataset.dataset_id)
    assert unexpected.read_text(encoding="utf-8") == "keep"
    assert service.get(dataset.dataset_id) == dataset
    unexpected.unlink()
    service.delete(dataset.dataset_id)
    assert service.list() == []


@pytest.mark.parametrize("filename", [None, "", " ", "bad\x00.csv"])
def test_missing_or_invalid_filename(service: DatasetService, filename: str | None) -> None:
    with pytest.raises(IngestionError, match="filename"):
        service.ingest(BytesIO(b"a\n1\n"), filename)


def test_config_can_disable_excel(tmp_path: Path) -> None:
    service = DatasetService(
        Settings(data_dir=tmp_path, allowed_file_extensions=[".csv"]), InMemoryDatasetRegistry()
    )
    with pytest.raises(IngestionError) as caught:
        service.ingest(BytesIO(b"anything"), "a.xlsx")
    assert caught.value.status_code == 415


@pytest.mark.parametrize("extension", ["csv", "xlsx"])
def test_api_lifecycle(client: TestClient, tmp_path: Path, extension: str) -> None:
    raw = (
        b"id,value\n001,2\n"
        if extension == "csv"
        else workbook_bytes([["id", "value"], ["001", 2]])
    )
    response = client.post(
        "/datasets/upload", files={"file": ("sales." + extension, raw, "application/octet-stream")}
    )
    assert response.status_code == 201
    metadata = response.json()
    dataset_id = UUID(metadata["dataset_id"])
    assert metadata["columns"] == ["id", "value"]
    assert metadata["row_count"] == 1
    assert "storage_path" not in metadata
    assert "dataframe" not in metadata
    assert "data" not in metadata
    path = tmp_path / "uploads" / str(dataset_id) / ("original." + extension)
    assert path.read_bytes() == raw
    assert client.get(f"/datasets/{dataset_id}").json() == metadata
    assert client.get("/datasets").json() == [metadata]
    response = client.delete(f"/datasets/{dataset_id}")
    assert response.status_code == 204
    assert response.content == b""
    assert not path.exists()
    assert not path.parent.exists()
    assert client.get("/datasets").json() == []
    assert client.get(f"/datasets/{dataset_id}").status_code == 404
    assert client.delete(f"/datasets/{dataset_id}").status_code == 404


def test_api_preview_returns_only_five_safe_source_rows(client: TestClient) -> None:
    long_text = "x" * 220
    raw = workbook_bytes(
        [
            ["id", "note", "active", "created", "optional"],
            [1, long_text, True, datetime(2026, 10, 1, 9, 30), None],
            [2, "second", False, datetime(2026, 10, 2), "present"],
            [3, "third", True, datetime(2026, 10, 3), None],
            [4, "fourth", False, datetime(2026, 10, 4), None],
            [5, "fifth", True, datetime(2026, 10, 5), None],
            [6, "must not be returned", False, datetime(2026, 10, 6), None],
        ]
    )
    upload = client.post("/datasets/upload", files={"file": ("sample.xlsx", raw)})
    assert upload.status_code == 201

    response = client.get(f"/datasets/{upload.json()['dataset_id']}/preview")

    assert response.status_code == 200
    preview = response.json()
    assert preview["columns"] == ["id", "note", "active", "created", "optional"]
    assert preview["displayed_row_count"] == 5
    assert preview["total_row_count"] == 6
    assert len(preview["rows"]) == 5
    assert preview["rows"][0] == [
        1,
        "x" * 199 + "…",
        True,
        "2026-10-01T09:30:00",
        None,
    ]
    assert preview["rows"][-1][0] == 5
    assert preview["truncated_cell_count"] == 1


@pytest.mark.parametrize(
    ("filename", "raw", "status", "code"),
    [
        ("a.txt", b"a\n1", 415, "unsupported_extension"),
        ("a.csv", b"a\n1,2", 422, "malformed_csv"),
        ("a.xlsx", b"bad", 422, "malformed_excel"),
        ("a.csv", b"", 422, "empty_dataset"),
        ("a.csv", b"a\n\xff", 422, "invalid_encoding"),
        ("a.csv", b"a,a\n1,2", 422, "invalid_columns"),
        ("a.csv", b"x" * (1024 * 1024 + 1), 413, "file_too_large"),
    ],
    ids=["unsupported", "csv", "xlsx", "empty", "encoding", "columns", "oversized"],
)
def test_api_errors(client: TestClient, filename: str, raw: bytes, status: int, code: str) -> None:
    response = client.post("/datasets/upload", files={"file": (filename, raw, "text/csv")})
    assert response.status_code == status
    assert response.json()["detail"]["code"] == code
    assert "Traceback" not in response.text
    assert client.get("/datasets").json() == []


def test_api_unknown_and_invalid_ids(client: TestClient) -> None:
    for method in (client.get, client.delete):
        response = method(f"/datasets/{uuid4()}")
        assert response.status_code == 404
        assert response.json()["detail"]["code"] == "dataset_not_found"
        assert method("/datasets/not-a-uuid").status_code == 422
    assert client.post("/datasets/upload").status_code == 422


def test_api_filename_traversal(client: TestClient, tmp_path: Path) -> None:
    response = client.post(
        "/datasets/upload", files={"file": ("../../outside.csv", b"a\n1\n", "text/csv")}
    )
    assert response.status_code == 201
    assert not (tmp_path / "outside.csv").exists()
    files = list((tmp_path / "uploads").glob("*/original.csv"))
    assert len(files) == 1
    assert files[0].parent.name == response.json()["dataset_id"]


def test_storage_error_is_sanitized(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def denied_mkdir(
        path: Path, mode: int = 0o777, parents: bool = False, exist_ok: bool = False
    ) -> None:
        raise PermissionError("private/path secret-credential")

    monkeypatch.setattr(Path, "mkdir", denied_mkdir)
    response = client.post("/datasets/upload", files={"file": ("a.csv", b"a\n1\n")})
    assert response.status_code == 500
    assert response.json()["detail"]["code"] == "storage_error"
    assert "private/path" not in response.text + caplog.text
    assert "secret-credential" not in response.text + caplog.text
    assert "storage operation failed" in caplog.text


def test_missing_original_is_controlled(client: TestClient) -> None:
    response = client.post("/datasets/upload", files={"file": ("a.csv", b"a\n1\n")})
    dataset_id = UUID(response.json()["dataset_id"])
    application = cast(FastAPI, client.app)
    service = cast(DatasetService, application.state.dataset_service)
    service.get(dataset_id).storage_path.unlink()
    with pytest.raises(IngestionError, match="storage is unavailable"):
        service.load_dataframe(dataset_id)
    assert client.delete(f"/datasets/{dataset_id}").status_code == 204
