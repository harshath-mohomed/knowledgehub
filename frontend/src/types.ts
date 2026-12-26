export interface KnowledgeDocument {
  id: string
  filename: string
  file_type: string
  file_size: number
  sha256: string
  uploaded_at: string
  page_count: number | null
  processing_status: string
  text_length: number
}

export interface UploadResponse {
  results: Array<{
    id?: string
    filename: string
    status: string
    message?: string
    text_length?: number
    page_count?: number | null
  }>
  errors: Array<{ filename: string; error: string }>
}
