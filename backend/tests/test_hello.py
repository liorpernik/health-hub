from fastapi.testclient import TestClient

from main import app


def test_hello_api():
	client = TestClient(app)
	response = client.get("/api/hello")

	assert response.status_code == 200
	assert response.json() == {"message": "Hello from Health Hub!"}
