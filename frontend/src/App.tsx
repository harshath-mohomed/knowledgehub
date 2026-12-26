import { useEffect, useMemo, useRef, useState } from 'react'
import {
  BookOpen, BrainCircuit, CheckCircle2, ChevronRight, File,
  FileText, FileType2, FolderOpen, HardDrive, LayoutDashboard,
  Library, LoaderCircle, Plus, Search, ShieldCheck, Trash2,
  UploadCloud, X, AlertCircle,
} from 'lucide-react'
import { deleteDocument, getDocumentContent, getDocuments, getHealth, uploadDocuments } from './api'
import type { KnowledgeDocument } from './types'

function formatBytes(bytes: number) {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

function formatDate(value: string) {
  return new Date(value).toLocaleString()
}

function fileIcon(type: string) {
  if (type === 'pdf') return <FileText size={19} />
  if (type === 'docx') return <FileType2 size={19} />
  return <File size={19} />
}

export default function App() {
  const [documents, setDocuments] = useState<KnowledgeDocument[]>([])
  const [query, setQuery] = useState('')
  const [loading, setLoading] = useState(true)
  const [uploading, setUploading] = useState(false)
  const [apiOnline, setApiOnline] = useState(false)
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')
  const [selected, setSelected] = useState<{
    filename: string; content: string; page_count: number | null
  } | null>(null)
  const fileInput = useRef<HTMLInputElement>(null)

  async function refresh() {
    try {
      const [items, health] = await Promise.all([getDocuments(), getHealth()])
      setDocuments(items)
      setApiOnline(health.status === 'ok')
      setError('')
    } catch (err) {
      setApiOnline(false)
      setError(err instanceof Error ? err.message : 'Could not connect to the API.')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => { void refresh() }, [])

  const filtered = useMemo(() => documents.filter(doc =>
    doc.filename.toLowerCase().includes(query.toLowerCase()) ||
    doc.file_type.toLowerCase().includes(query.toLowerCase())
  ), [documents, query])

  const totalBytes = documents.reduce((sum, doc) => sum + doc.file_size, 0)
  const totalPages = documents.reduce((sum, doc) => sum + (doc.page_count || 0), 0)

  async function handleUpload(fileList: FileList | null) {
    if (!fileList?.length) return
    setUploading(true)
    setNotice('')
    setError('')
    try {
      const response = await uploadDocuments(Array.from(fileList))
      const uploaded = response.results.filter(item => item.status === 'uploaded').length
      const duplicates = response.results.filter(item => item.status === 'duplicate').length
      const failures = response.errors.length
      setNotice(`${uploaded} uploaded · ${duplicates} duplicate(s) · ${failures} error(s)`)
      if (failures) {
        setError(response.errors.map(item => `${item.filename}: ${item.error}`).join(' | '))
      }
      await refresh()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Upload failed.')
    } finally {
      setUploading(false)
      if (fileInput.current) fileInput.current.value = ''
    }
  }

  async function openDocument(doc: KnowledgeDocument) {
    try {
      const data = await getDocumentContent(doc.id)
      setSelected(data)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not open document.')
    }
  }

  async function removeDocument(doc: KnowledgeDocument) {
    if (!window.confirm(`Delete "${doc.filename}" from KnowledgeHub?`)) return
    try {
      await deleteDocument(doc.id)
      if (selected?.filename === doc.filename) setSelected(null)
      setNotice(`Deleted ${doc.filename}`)
      await refresh()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Delete failed.')
    }
  }

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand">
          <div className="brand-mark"><BrainCircuit size={22} /></div>
          <div><strong>KnowledgeHub</strong><span>PERSONAL KNOWLEDGE BASE</span></div>
        </div>

        <div className="nav-label">WORKSPACE</div>
        <button className="nav-item active"><LayoutDashboard size={17} /> Dashboard</button>
        <button className="nav-item"><Library size={17} /> My Library <span className="nav-count">{documents.length}</span></button>
        <button className="nav-item" disabled><BookOpen size={17} /> Reader <span className="soon">SOON</span></button>
        <button className="nav-item" disabled><Search size={17} /> AI Search <span className="soon">SOON</span></button>

        <div className="nav-label collections-label">COLLECTIONS</div>
        <div className="empty-collection"><FolderOpen size={16} /> Collections arrive in Phase 6</div>

        <div className="sidebar-bottom">
          <div className="privacy-card">
            <ShieldCheck size={18} />
            <div><strong>Local-first storage</strong><span>Your documents stay on this device.</span></div>
          </div>
          <div className="user-row"><div className="avatar">KH</div><div><strong>Personal Workspace</strong><span>Local instance</span></div></div>
        </div>
      </aside>

      <main className="main">
        <header className="topbar">
          <div className="breadcrumb">Workspace <ChevronRight size={14} /> <strong>Dashboard</strong></div>
          <div className={`connection ${apiOnline ? 'online' : 'offline'}`}>
            <span className="status-dot" /> {apiOnline ? 'API connected' : 'API disconnected'}
          </div>
        </header>

        <div className="content">
          <section className="welcome-row">
            <div>
              <div className="eyebrow">YOUR KNOWLEDGE, ORGANIZED</div>
              <h1>Good to see you.</h1>
              <p>Your personal library is ready. Add documents to start building your knowledge base.</p>
            </div>
            <button className="primary-button" onClick={() => fileInput.current?.click()} disabled={!apiOnline || uploading}>
              {uploading ? <LoaderCircle className="spin" size={17} /> : <Plus size={18} />}
              {uploading ? 'Uploading...' : 'Add documents'}
            </button>
            <input
              ref={fileInput}
              className="hidden"
              type="file"
              multiple
              accept=".pdf,.docx,.txt"
              onChange={event => void handleUpload(event.target.files)}
            />
          </section>

          {notice && <div className="notice"><CheckCircle2 size={17} />{notice}<button onClick={() => setNotice('')}><X size={15}/></button></div>}
          {error && <div className="error-banner"><AlertCircle size={17}/><span>{error}</span><button onClick={() => setError('')}><X size={15}/></button></div>}

          <section className="stats-grid">
            <Stat icon={<Library />} label="Total documents" value={String(documents.length)} detail="In your library" />
            <Stat icon={<FileText />} label="Pages indexed" value={totalPages.toLocaleString()} detail="PDF pages extracted" />
            <Stat icon={<HardDrive />} label="Storage used" value={formatBytes(totalBytes)} detail="Original uploaded files" />
            <Stat icon={<CheckCircle2 />} label="Ready to use" value={String(documents.filter(d => d.processing_status === 'ready').length)} detail="Successfully processed" />
          </section>

          <section className="library-section">
            <div className="section-heading">
              <div><h2>Recent documents</h2><p>Manage and preview your uploaded files.</p></div>
              <div className="search-box"><Search size={16}/><input value={query} onChange={e => setQuery(e.target.value)} placeholder="Search filenames..." /></div>
            </div>

            <div className="table-wrap">
              <table>
                <thead><tr><th>DOCUMENT</th><th>TYPE</th><th>SIZE</th><th>UPLOADED</th><th>STATUS</th><th></th></tr></thead>
                <tbody>
                  {loading ? (
                    <tr><td colSpan={6} className="empty-state"><LoaderCircle className="spin" /> Loading your library...</td></tr>
                  ) : filtered.length === 0 ? (
                    <tr><td colSpan={6}><div className="empty-state">
                      <div className="empty-icon"><UploadCloud size={25}/></div>
                      <strong>{query ? 'No matching documents' : 'Your library is empty'}</strong>
                      <span>{query ? 'Try another filename.' : 'Upload PDF, DOCX or TXT files to get started.'}</span>
                      {!query && <button className="secondary-button" onClick={() => fileInput.current?.click()}><Plus size={16}/> Upload your first document</button>}
                    </div></td></tr>
                  ) : filtered.map(doc => (
                    <tr key={doc.id}>
                      <td><button className="file-name" onClick={() => void openDocument(doc)}><span className={`file-icon ${doc.file_type}`}>{fileIcon(doc.file_type)}</span><span>{doc.filename}</span></button></td>
                      <td><span className="type-pill">{doc.file_type.toUpperCase()}</span></td>
                      <td>{formatBytes(doc.file_size)}</td>
                      <td>{formatDate(doc.uploaded_at)}</td>
                      <td><span className="ready-pill"><span/> Ready</span></td>
                      <td><button className="icon-button danger" title="Delete document" onClick={() => void removeDocument(doc)}><Trash2 size={16}/></button></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="table-footer"><span>{filtered.length} document{filtered.length === 1 ? '' : 's'}</span><span>Maximum file size: 50 MB each</span></div>
          </section>

          <section className="phase-note">
            <div className="phase-icon"><BrainCircuit size={20}/></div>
            <div><strong>Your knowledge system is taking shape</strong><p>Document management is active. Semantic search, AI chat, notes and learning tools will be added in upcoming phases.</p></div>
            <span className="phase-tag">PHASE 1</span>
          </section>
        </div>
      </main>

      {selected && <div className="modal-backdrop" onClick={() => setSelected(null)}>
        <section className="reader-modal" onClick={e => e.stopPropagation()}>
          <header><div><FileText size={18}/><strong>{selected.filename}</strong></div><button className="icon-button" onClick={() => setSelected(null)}><X size={19}/></button></header>
          <div className="reader-meta">{selected.page_count ? `${selected.page_count} pages` : 'Document text'} · Extracted text preview</div>
          <pre>{selected.content}</pre>
        </section>
      </div>}
    </div>
  )
}

function Stat({ icon, label, value, detail }: {
  icon: React.ReactNode; label: string; value: string; detail: string
}) {
  return <div className="stat-card"><div className="stat-top"><span>{label}</span><div className="stat-icon">{icon}</div></div><strong>{value}</strong><small>{detail}</small></div>
}
