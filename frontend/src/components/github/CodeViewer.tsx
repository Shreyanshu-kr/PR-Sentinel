import { Fragment, useEffect, useRef, useState, type ReactNode } from 'react'
import {
  AlertCircle,
  Check,
  Copy,
  FileCode2,
  FileWarning,
  Loader2,
  ShieldAlert,
} from 'lucide-react'
import type { FileContentResponse } from '../../types/github'

interface CodeViewerProps {
  file: FileContentResponse | null
  loading: boolean
  error: string | null
  selectedPath: string | null
  onReviewFile?: () => void
  reviewLoading?: boolean
  highlightedLine?: number | null
}

const KEYWORDS = new Set([
  'async',
  'await',
  'break',
  'case',
  'catch',
  'class',
  'const',
  'continue',
  'def',
  'default',
  'elif',
  'else',
  'export',
  'extends',
  'false',
  'False',
  'finally',
  'for',
  'from',
  'function',
  'if',
  'implements',
  'import',
  'in',
  'include',
  'int',
  'interface',
  'let',
  'new',
  'None',
  'null',
  'pass',
  'private',
  'public',
  'raise',
  'return',
  'static',
  'struct',
  'switch',
  'throw',
  'true',
  'True',
  'try',
  'type',
  'typedef',
  'using',
  'var',
  'void',
  'while',
  'with',
  'yield',
])

const TOKEN_PATTERN =
  /(\/\/.*$|#.*$|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`|\b\d+(?:\.\d+)?\b|\b[A-Za-z_][A-Za-z0-9_]*\b)/

/**
 * Lightweight tokenizer that renders strictly as React text/span nodes.
 * Never uses dangerouslySetInnerHTML so untrusted repository content cannot inject HTML.
 */
function highlightLine(line: string, language: string): ReactNode {
  if (language === 'text' || language === 'markdown') {
    return line || ' '
  }

  const commentPrefix = language === 'python' || language === 'yaml' || language === 'bash' || language === 'toml' ? '#' : '//'
  const trimmed = line.trimStart()
  if (trimmed.startsWith(commentPrefix)) {
    return <span className="text-slate-500 italic">{line}</span>
  }

  const parts = line.split(TOKEN_PATTERN)
  return parts.map((part, idx) => {
    if (!part) return null
    if (
      (part.startsWith('//') && commentPrefix === '//') ||
      (part.startsWith('#') && commentPrefix === '#')
    ) {
      return (
        <span key={idx} className="text-slate-500 italic">
          {part}
        </span>
      )
    }
    if (
      (part.startsWith('"') && part.endsWith('"')) ||
      (part.startsWith("'") && part.endsWith("'")) ||
      (part.startsWith('`') && part.endsWith('`'))
    ) {
      return (
        <span key={idx} className="text-emerald-300">
          {part}
        </span>
      )
    }
    if (/^\d+(?:\.\d+)?$/.test(part)) {
      return (
        <span key={idx} className="text-amber-300">
          {part}
        </span>
      )
    }
    if (KEYWORDS.has(part)) {
      return (
        <span key={idx} className="text-indigo-300 font-medium">
          {part}
        </span>
      )
    }
    return <Fragment key={idx}>{part}</Fragment>
  })
}

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`
}

export default function CodeViewer({
  file,
  loading,
  error,
  selectedPath,
  onReviewFile,
  reviewLoading = false,
  highlightedLine = null,
}: CodeViewerProps) {
  const [copied, setCopied] = useState(false)
  const lineRefs = useRef<Map<number, HTMLDivElement>>(new Map())

  const isReadableFile = Boolean(file && !loading && !error && !file.is_binary && file.content !== null)

  useEffect(() => {
    if (!highlightedLine || !isReadableFile) return
    const target = lineRefs.current.get(highlightedLine)
    if (target && typeof target.scrollIntoView === 'function') {
      target.scrollIntoView({ behavior: 'smooth', block: 'center' })
    }
  }, [highlightedLine, isReadableFile, file?.path])

  const handleCopy = async () => {
    if (!file?.content) return
    try {
      await navigator.clipboard.writeText(file.content)
      setCopied(true)
      window.setTimeout(() => setCopied(false), 1800)
    } catch {
      // Clipboard API may be unavailable in restricted browser contexts
    }
  }

  return (
    <section className="flex h-[580px] flex-col rounded-xl border border-slate-800 bg-slate-900/70">
      <div className="flex items-center justify-between gap-3 border-b border-slate-800 px-4 py-3">
        <div className="flex min-w-0 items-center gap-2.5">
          <FileCode2 className="h-4 w-4 shrink-0 text-indigo-400" />
          <div className="min-w-0">
            <h3 className="truncate text-sm font-semibold text-slate-100">
              {file?.name || selectedPath?.split('/').pop() || 'Source Code Viewer'}
            </h3>
            {(file?.path || selectedPath) && (
              <p className="truncate font-mono text-[11px] text-slate-500">
                {file?.path || selectedPath}
              </p>
            )}
          </div>
        </div>

        {file && (
          <div className="flex shrink-0 items-center gap-2">
            <span className="rounded-md border border-slate-800 bg-slate-950 px-2 py-0.5 font-mono text-[11px] text-slate-300">
              {file.language}
            </span>
            <span className="hidden rounded-md border border-slate-800 bg-slate-950 px-2 py-0.5 text-[11px] text-slate-400 sm:inline">
              {formatBytes(file.size)}
            </span>
            {file.content !== null && !file.is_binary && (
              <>
                <button
                  type="button"
                  onClick={() => void handleCopy()}
                  className="inline-flex items-center gap-1 rounded-md border border-slate-700 bg-slate-950 px-2.5 py-1 text-xs text-slate-300 transition hover:bg-slate-800 hover:text-white cursor-pointer"
                >
                  {copied ? (
                    <>
                      <Check className="h-3.5 w-3.5 text-emerald-400" />
                      Copied
                    </>
                  ) : (
                    <>
                      <Copy className="h-3.5 w-3.5" />
                      Copy
                    </>
                  )}
                </button>
                {onReviewFile && (
                  <button
                    type="button"
                    onClick={onReviewFile}
                    disabled={!isReadableFile || reviewLoading}
                    aria-label="Review This File"
                    className="inline-flex items-center gap-1.5 rounded-md bg-indigo-600 px-3 py-1 text-xs font-semibold text-white transition hover:bg-indigo-500 disabled:cursor-not-allowed disabled:opacity-60 cursor-pointer"
                  >
                    {reviewLoading ? (
                      <>
                        <Loader2 className="h-3.5 w-3.5 animate-spin" />
                        Reviewing...
                      </>
                    ) : (
                      <>
                        <ShieldAlert className="h-3.5 w-3.5" />
                        Review This File
                      </>
                    )}
                  </button>
                )}
              </>
            )}
          </div>
        )}
      </div>

      <div className="flex-1 overflow-auto bg-slate-950/60">
        {loading ? (
          <div className="flex h-full flex-col items-center justify-center gap-2 text-xs text-slate-400">
            <Loader2 className="h-5 w-5 animate-spin text-indigo-400" />
            <span>Loading source file...</span>
          </div>
        ) : error ? (
          <div className="flex h-full flex-col items-center justify-center px-6 text-center">
            <AlertCircle className="h-8 w-8 text-rose-400" />
            <p className="mt-3 text-sm font-medium text-rose-200">
              Unable to load file
            </p>
            <p className="mt-1 max-w-md text-xs text-slate-400">{error}</p>
          </div>
        ) : !file ? (
          <div className="flex h-full flex-col items-center justify-center px-6 text-center">
            <FileCode2 className="h-8 w-8 text-slate-700" />
            <p className="mt-3 text-sm font-medium text-slate-300">
              Select a file to inspect
            </p>
            <p className="mt-1 max-w-sm text-xs text-slate-500">
              Choose any file from the Repository Explorer on the left to safely view its source code.
            </p>
          </div>
        ) : file.is_binary || file.content === null ? (
          <div className="flex h-full flex-col items-center justify-center px-6 text-center">
            <FileWarning className="h-8 w-8 text-amber-400" />
            <p className="mt-3 text-sm font-medium text-slate-200">
              Preview unavailable
            </p>
            <p className="mt-1 max-w-md text-xs text-slate-400">
              {file.message || 'This file cannot be displayed safely as text.'}
            </p>
          </div>
        ) : (
          <pre className="p-4 font-mono text-xs leading-6 text-slate-200">
            <code>
              {file.content.split('\n').map((line, index) => {
                const lineNum = index + 1
                const isHighlighted = highlightedLine === lineNum
                return (
                  <div
                    key={index}
                    ref={(el) => {
                      if (el) {
                        lineRefs.current.set(lineNum, el)
                      } else {
                        lineRefs.current.delete(lineNum)
                      }
                    }}
                    data-line-number={lineNum}
                    className={`flex transition-colors ${
                      isHighlighted
                        ? 'bg-amber-500/15 ring-1 ring-inset ring-amber-500/30'
                        : 'hover:bg-slate-900/80'
                    }`}
                  >
                    <span
                      className={`mr-4 w-10 shrink-0 select-none text-right ${
                        isHighlighted ? 'text-amber-300 font-semibold' : 'text-slate-600'
                      }`}
                    >
                      {lineNum}
                    </span>
                    <span className="whitespace-pre">
                      {highlightLine(line, file.language)}
                    </span>
                  </div>
                )
              })}
            </code>
          </pre>
        )}
      </div>
    </section>
  )
}
