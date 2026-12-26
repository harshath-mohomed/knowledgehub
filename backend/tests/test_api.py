from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)

def test_health():
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"

def test_list_documents():
    response = client.get("/api/documents")
    assert response.status_code == 200
    assert "documents" in response.json()

def test_reject_unsupported_file():
    response = client.post(
        "/api/documents/upload",
        files=[("files", ("malware.exe", b"not a supported document", "application/octet-stream"))],
    )
    assert response.status_code == 400
    assert response.json()["errors"]
