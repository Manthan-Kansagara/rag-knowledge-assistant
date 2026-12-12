import uuid
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models.chunk import EMBEDDING_DIMENSION, Chunk
from app.models.document import Document
from app.models.user import User


def test_upload_txt_document_succeeds_and_uses_random_filename(
    client: TestClient,
    db_session: Session,
    user_auth_headers: dict[str, str],
    test_settings: Settings,
) -> None:
    content = b"Company policy: all engineers get 20 paid vacation days."
    response = client.post(
        "/api/v1/documents",
        headers=user_auth_headers,
        files={"file": ("../../secret-folder/handbook.txt", content, "text/plain")},
        data={"visibility": "private", "title": "  Engineering Handbook  "},
    )

    assert response.status_code == 202
    body = response.json()
    assert body["title"] == "Engineering Handbook"
    assert body["original_filename"] == "handbook.txt"
    assert body["file_type"] == "txt"
    assert body["file_size"] == len(content)
    assert body["status"] == "processing"
    assert body["visibility"] == "private"
    assert "stored_filename" not in body

    doc = db_session.get(Document, uuid.UUID(body["id"]))
    assert doc is not None
    assert doc.stored_filename != "handbook.txt"
    assert doc.stored_filename.endswith(".txt")
    saved_path = Path(test_settings.upload_dir) / doc.stored_filename
    assert saved_path.exists()
    assert saved_path.read_bytes() == content


def test_upload_pdf_and_docx_magic_headers_succeed(
    client: TestClient,
    user_auth_headers: dict[str, str],
) -> None:
    pdf_resp = client.post(
        "/api/v1/documents",
        headers=user_auth_headers,
        files={"file": ("guide.pdf", b"%PDF-1.4\n%fake-pdf-body", "application/pdf")},
    )
    assert pdf_resp.status_code == 202
    assert pdf_resp.json()["file_type"] == "pdf"

    docx_resp = client.post(
        "/api/v1/documents",
        headers=user_auth_headers,
        files={
            "file": (
                "notes.docx",
                b"PK\x03\x04fake-docx-zip-content",
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )
    assert docx_resp.status_code == 202
    assert docx_resp.json()["file_type"] == "docx"


def test_upload_rejects_invalid_extension_mime_or_spoofed_bytes(
    client: TestClient,
    user_auth_headers: dict[str, str],
    test_settings: Settings,
) -> None:
    upload_dir = Path(test_settings.upload_dir)
    before_files = set(upload_dir.iterdir()) if upload_dir.exists() else set()

    bad_ext = client.post(
        "/api/v1/documents",
        headers=user_auth_headers,
        files={"file": ("script.py", b"print('hi')", "text/plain")},
    )
    assert bad_ext.status_code == 400
    assert bad_ext.json()["error"]["code"] == "UNSUPPORTED_FILE_TYPE"

    bad_mime = client.post(
        "/api/v1/documents",
        headers=user_auth_headers,
        files={"file": ("doc.pdf", b"%PDF-1.4", "text/plain")},
    )
    assert bad_mime.status_code == 400
    assert bad_mime.json()["error"]["code"] == "UNSUPPORTED_FILE_TYPE"

    spoofed_pdf = client.post(
        "/api/v1/documents",
        headers=user_auth_headers,
        files={"file": ("fake.pdf", b"MZ-not-a-pdf", "application/pdf")},
    )
    assert spoofed_pdf.status_code == 400
    assert spoofed_pdf.json()["error"]["code"] == "UNSUPPORTED_FILE_TYPE"

    binary_txt = client.post(
        "/api/v1/documents",
        headers=user_auth_headers,
        files={"file": ("binary.txt", b"hello\x00world", "text/plain")},
    )
    assert binary_txt.status_code == 400
    assert binary_txt.json()["error"]["code"] == "UNSUPPORTED_FILE_TYPE"

    after_files = set(upload_dir.iterdir()) if upload_dir.exists() else set()
    assert after_files == before_files


def test_upload_rejects_empty_and_oversized_files(
    client: TestClient,
    user_auth_headers: dict[str, str],
    test_settings: Settings,
) -> None:
    empty_resp = client.post(
        "/api/v1/documents",
        headers=user_auth_headers,
        files={"file": ("empty.md", b"", "text/markdown")},
    )
    assert empty_resp.status_code == 400
    assert empty_resp.json()["error"]["code"] == "EMPTY_FILE"

    oversized = b"a" * (test_settings.max_upload_bytes + 10)
    big_resp = client.post(
        "/api/v1/documents",
        headers=user_auth_headers,
        files={"file": ("huge.txt", oversized, "text/plain")},
    )
    assert big_resp.status_code == 413
    assert big_resp.json()["error"]["code"] in {"FILE_TOO_LARGE", "CONTENT_TOO_LARGE"}


def test_duplicate_upload_returns_409_for_same_user_but_allows_other_user(
    client: TestClient,
    user_auth_headers: dict[str, str],
    second_user_auth_headers: dict[str, str],
) -> None:
    payload = b"# Onboarding Guide\nWelcome to the engineering team."
    first = client.post(
        "/api/v1/documents",
        headers=user_auth_headers,
        files={"file": ("onboarding.md", payload, "text/markdown")},
    )
    assert first.status_code == 202

    duplicate = client.post(
        "/api/v1/documents",
        headers=user_auth_headers,
        files={"file": ("onboarding-copy.md", payload, "text/markdown")},
    )
    assert duplicate.status_code == 409
    err = duplicate.json()["error"]
    assert err["code"] == "DUPLICATE_DOCUMENT"
    assert err["details"]["existing_document_id"] == first.json()["id"]

    other_user_upload = client.post(
        "/api/v1/documents",
        headers=second_user_auth_headers,
        files={"file": ("onboarding.md", payload, "text/markdown")},
    )
    assert other_user_upload.status_code == 202


def test_documents_endpoints_require_authentication(client: TestClient) -> None:
    doc_id = uuid.uuid4()
    assert client.post("/api/v1/documents").status_code == 401
    assert client.get("/api/v1/documents").status_code == 401
    assert client.get(f"/api/v1/documents/{doc_id}").status_code == 401
    assert (
        client.patch(f"/api/v1/documents/{doc_id}", json={"visibility": "shared"}).status_code
        == 401
    )
    assert client.delete(f"/api/v1/documents/{doc_id}").status_code == 401


def test_document_visibility_access_and_ownership_rules(
    client: TestClient,
    user_auth_headers: dict[str, str],
    second_user_auth_headers: dict[str, str],
    admin_auth_headers: dict[str, str],
) -> None:
    private_resp = client.post(
        "/api/v1/documents",
        headers=user_auth_headers,
        files={"file": ("private.txt", b"Secret notes", "text/plain")},
        data={"visibility": "private"},
    )
    assert private_resp.status_code == 202
    private_id = private_resp.json()["id"]

    shared_resp = client.post(
        "/api/v1/documents",
        headers=user_auth_headers,
        files={"file": ("shared.txt", b"Public FAQ", "text/plain")},
        data={"visibility": "shared"},
    )
    assert shared_resp.status_code == 202
    shared_id = shared_resp.json()["id"]

    # Another user cannot read, modify, or delete someone else's private document.
    assert (
        client.get(f"/api/v1/documents/{private_id}", headers=second_user_auth_headers).status_code
        == 403
    )
    assert (
        client.patch(
            f"/api/v1/documents/{private_id}",
            headers=second_user_auth_headers,
            json={"visibility": "shared"},
        ).status_code
        == 403
    )
    assert (
        client.delete(
            f"/api/v1/documents/{private_id}",
            headers=second_user_auth_headers,
        ).status_code
        == 403
    )

    # Another user can read a shared document in their list, but cannot edit/delete it.
    assert (
        client.get(f"/api/v1/documents/{shared_id}", headers=second_user_auth_headers).status_code
        == 200
    )
    assert (
        client.patch(
            f"/api/v1/documents/{shared_id}",
            headers=second_user_auth_headers,
            json={"visibility": "private"},
        ).status_code
        == 403
    )
    assert (
        client.delete(
            f"/api/v1/documents/{shared_id}",
            headers=second_user_auth_headers,
        ).status_code
        == 403
    )

    second_list = client.get("/api/v1/documents", headers=second_user_auth_headers).json()
    assert second_list["total"] == 1
    assert second_list["items"][0]["id"] == shared_id

    # Admin can inspect all documents and toggle visibility.
    admin_list = client.get("/api/v1/documents?limit=1&offset=0", headers=admin_auth_headers).json()
    assert admin_list["total"] == 2
    assert len(admin_list["items"]) == 1

    patch_resp = client.patch(
        f"/api/v1/documents/{private_id}",
        headers=user_auth_headers,
        json={"visibility": "shared"},
    )
    assert patch_resp.status_code == 200
    assert patch_resp.json()["visibility"] == "shared"
    assert (
        client.get(f"/api/v1/documents/{private_id}", headers=second_user_auth_headers).status_code
        == 200
    )


def test_delete_document_removes_db_row_chunks_and_file(
    client: TestClient,
    db_session: Session,
    regular_user: User,
    user_auth_headers: dict[str, str],
    test_settings: Settings,
) -> None:
    upload_resp = client.post(
        "/api/v1/documents",
        headers=user_auth_headers,
        files={"file": ("cleanup.txt", b"Chunkable text", "text/plain")},
    )
    assert upload_resp.status_code == 202
    doc_id = uuid.UUID(upload_resp.json()["id"])

    doc = db_session.get(Document, doc_id)
    assert doc is not None
    stored_path = Path(test_settings.upload_dir) / doc.stored_filename
    assert stored_path.exists()

    chunk = Chunk(
        document_id=doc.id,
        chunk_index=0,
        content="Chunkable text",
        page_number=1,
        char_start=0,
        char_end=14,
        embedding=[0.01] * EMBEDDING_DIMENSION,
        embedding_model="text-embedding-3-small",
        token_estimate=3,
    )
    db_session.add(chunk)
    db_session.commit()
    chunk_id = chunk.id

    del_resp = client.delete(f"/api/v1/documents/{doc_id}", headers=user_auth_headers)
    assert del_resp.status_code == 204
    assert not stored_path.exists()
    db_session.expunge_all()
    assert db_session.get(Document, doc_id) is None
    assert db_session.get(Chunk, chunk_id) is None

    assert client.get(f"/api/v1/documents/{doc_id}", headers=user_auth_headers).status_code == 404
    assert (
        client.delete(f"/api/v1/documents/{doc_id}", headers=user_auth_headers).status_code == 404
    )
