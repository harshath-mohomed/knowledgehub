from fastapi.testclient import TestClient
from app.main import app, init_db
from app.services.intelligence import is_heading, make_chunks

init_db()
client = TestClient(app)

def test_phase2_health_version():
    r = client.get('/api/health')
    assert r.status_code == 200 and r.json()['version'] == '0.2.0'

def test_heading_detection():
    assert is_heading('Chapter 3: Operating Systems')
    assert is_heading('3.2 Memory Management')
    assert not is_heading('This is an ordinary sentence with many words.')

def test_chunking_respects_character_limit():
    sections = [{'content': 'Network systems are interesting. ' * 120, 'page_start': 1, 'page_end': 2}]
    chunks = make_chunks(sections, limit=500, overlap=50)
    assert len(chunks) > 1
    assert all(len(x['content']) <= 500 for x in chunks)

def test_missing_structure_returns_404():
    assert client.get('/api/documents/missing/structure').status_code == 404

def test_missing_chunks_returns_404():
    assert client.get('/api/documents/missing/chunks').status_code == 404


def test_upload_txt_creates_sections_and_chunks():
    content = b"Chapter 1: Foundations\n\nKnowledge systems organize information.\n\nSection 1.1 Retrieval\n\nRetrieval finds relevant passages in a document. " * 20
    response = client.post('/api/documents/upload', files=[('files', ('phase2-test.txt', content, 'text/plain'))])
    assert response.status_code == 200
    result = response.json()['results'][0]
    assert result['status'] == 'uploaded'
    doc_id = result['id']
    structure = client.get(f'/api/documents/{doc_id}/structure').json()
    chunks = client.get(f'/api/documents/{doc_id}/chunks').json()
    assert len(structure['sections']) >= 1
    assert chunks['total'] >= 1
    assert result['chunk_count'] == chunks['total']
