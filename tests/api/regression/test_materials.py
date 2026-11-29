"""Run against an isolated API_BASE_URL with accessible S3 download URLs."""
from io import BytesIO
from pathlib import Path
from uuid import UUID, uuid4
from zipfile import ZipFile

import httpx
import pytest
import pytest_asyncio

pytestmark = [pytest.mark.regression, pytest.mark.asyncio]
MATERIALS = "/api/materials"
PDF = Path(__file__).resolve().parents[3] / "ml/data/sample.pdf"
DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def sample_docx():
    stream = BytesIO()
    with ZipFile(stream, "w") as archive:
        archive.writestr("[Content_Types].xml", (
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
            '</Types>'
        ))
        archive.writestr("_rels/.rels", (
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
            '</Relationships>'
        ))
        archive.writestr("word/document.xml", (
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            '<w:body><w:p><w:r><w:t>QA lecture</w:t></w:r></w:p></w:body></w:document>'
        ))
    return stream.getvalue()


@pytest.fixture
def owner(registered_user):
    return {"Authorization": "Bearer " + registered_user["response"]["accessToken"]}


@pytest_asyncio.fixture
async def course(api_client, owner):
    response = await api_client.post("/api/courses", headers=owner, json={
        "title": f"QA materials {uuid4().hex[:8]}", "courseDescription": "API test",
    })
    assert response.status_code == 201, response.status_code
    course_id = response.json()["courseId"]
    try:
        yield course_id
    finally:
        remaining = await list_materials(api_client, course_id, owner)
        for item in remaining["content"]:
            removed = await api_client.delete(f"{MATERIALS}/{item['materialId']}", headers=owner)
            assert removed.status_code == 204
        removed = await api_client.delete(f"/api/courses/{course_id}", headers=owner)
        assert removed.status_code == 204


async def upload(client, course_id, headers, name, data, mime):
    return await client.post(
        f"{MATERIALS}/upload", params={"courseId": course_id}, headers=headers,
        files={"file": (name, data, mime)},
    )


async def list_materials(client, course_id, headers):
    result = await client.get(MATERIALS, params={"courseId": course_id}, headers=headers)
    assert result.status_code == 200, result.status_code
    return result.json()


@pytest.mark.parametrize("kind", ["PDF", "DOCX"])
async def test_material_lifecycle(api_client, owner, course, kind):
    name = f"lecture.{kind.lower()}"
    data, mime = (PDF.read_bytes(), "application/pdf") if kind == "PDF" else (sample_docx(), DOCX_MIME)
    assert (await list_materials(api_client, course, owner))["content"] == []
    created = await upload(api_client, course, owner, name, data, mime)
    assert created.status_code == 201, created.status_code
    item = created.json()
    material_id = str(UUID(item["materialId"]))
    expected = dict(materialId=material_id, courseId=course, title=name, materialSize=len(data), typeMaterial=kind)
    assert expected.items() <= item.items()
    page = await list_materials(api_client, course, owner)
    assert page["totalElements"] == 1
    assert [row["materialId"] for row in page["content"]] == [material_id]
    path = f"{MATERIALS}/{material_id}"
    detail = await api_client.get(path, headers=owner)
    assert detail.status_code == 200
    # S3 receives the signed URL only, without the application's bearer token.
    async with httpx.AsyncClient(timeout=api_client.timeout) as storage:
        download = await storage.get(detail.json()["sourceUri"])
    assert download.status_code == 200
    assert download.content == data
    assert (await api_client.delete(path, headers=owner)).status_code == 204
    assert (await api_client.get(path, headers=owner)).status_code == 404
    assert (await list_materials(api_client, course, owner))["content"] == []


@pytest.mark.parametrize("case", ["empty", "short", "unsupported", "renamed", "too_large"])
async def test_invalid_file_is_not_saved(api_client, owner, course, case):
    name, data, mime = {
        "empty": ("empty.pdf", b"", "application/pdf"),
        "short": ("short.pdf", b"%PD", "application/pdf"),
        "unsupported": ("notes.txt", b"plain text", "text/plain"),
        "renamed": ("notes.pdf", b"plain text", "application/pdf"),
        "too_large": ("large.pdf", b"%PDF", "application/pdf"),
    }[case]
    if case == "too_large":
        data = data.ljust(50 * 1024 * 1024 + 1, b" ")
    result = await upload(api_client, course, owner, name, data, mime)
    assert result.status_code in ((400, 413) if case == "too_large" else (400,))
    assert (await list_materials(api_client, course, owner))["totalElements"] == 0


@pytest.mark.parametrize("identity", ["anonymous", "other_user"])
async def test_material_access_requires_owner(api_client, owner, course, registration_payload, identity):
    data = PDF.read_bytes()
    created = await upload(api_client, course, owner, "private.pdf", data, "application/pdf")
    assert created.status_code == 201
    material_id = created.json()["materialId"]
    path = f"{MATERIALS}/{material_id}"
    # A separate client has no owner cookies.
    async with httpx.AsyncClient(base_url=api_client.base_url, timeout=api_client.timeout) as visitor:
        headers = {}
        denied = 401
        if identity == "other_user":
            payload = dict(registration_payload, email=f"qa.{uuid4().hex}@example.test")
            signup = await visitor.post("/api/auth/register", json=payload)
            assert signup.status_code in (200, 201)
            headers = {"Authorization": "Bearer " + signup.json()["accessToken"]}
            denied = 403
        assert (await visitor.get(MATERIALS, params={"courseId": course}, headers=headers)).status_code == denied
        detail = await visitor.get(path, headers=headers)
        assert detail.status_code == denied
        assert (await upload(visitor, course, headers, "new.pdf", data, "application/pdf")).status_code == denied
        assert (await visitor.delete(path, headers=headers)).status_code == denied
    page = await list_materials(api_client, course, owner)
    assert [item["materialId"] for item in page["content"]] == [material_id]
