import type { KnowledgeDocument, UploadResponse } from './types'

const API_BASE = 'http://127.0.0.1:8000/api'

async function handleResponse<T>(response: Response): Promise<T> {
  if (!response.ok) {
    const body = await response.json().catch(() => ({}))
    throw new Error(body.detail || `Request failed (${response.status})`)
  }
  return response.json() as Promise<T>
}

export async function getHealth() {
  return handleResponse<{ status: string; service: string }>(
    await fetch(`${API_BASE}/health`),
  )
}

export async function getDocuments() {
  const data = await handleResponse<{ documents: KnowledgeDocument[] }>(
    await fetch(`${API_BASE}/documents`),
  )
  return data.documents
}

export async function uploadDocuments(files: File[]) {
  const form = new FormData()
  files.forEach(file => form.append('files', file))
  return handleResponse<UploadResponse>(
    await fetch(`${API_BASE}/documents/upload`, {
      method: 'POST',
      body: form,
    }),
  )
}

export async function deleteDocument(id: string) {
  return handleResponse<{ message: string }>(
    await fetch(`${API_BASE}/documents/${id}`, { method: 'DELETE' }),
  )
}

export async function getDocumentContent(id: string) {
  return handleResponse<{
    id: string
    filename: string
    content: string
    page_count: number | null
  }>(await fetch(`${API_BASE}/documents/${id}/content`))
}
