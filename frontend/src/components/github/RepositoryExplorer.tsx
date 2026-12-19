import { useMemo, useState } from 'react'
import {
  AlertTriangle,
  ChevronDown,
  ChevronRight,
  FileCode2,
  FileJson,
  FileText,
  FileType,
  Folder,
  FolderOpen,
  Loader2,
  Search,
} from 'lucide-react'
import type { RepositoryTreeResponse, TreeItem } from '../../types/github'

interface RepositoryExplorerProps {
  tree: RepositoryTreeResponse | null
  loading: boolean
  selectedPath: string | null
  onSelectFile: (path: string) => void
}

interface TreeNode {
  name: string
  path: string
  type: 'blob' | 'tree'
  size: number | null
  children: TreeNode[]
}

function buildHierarchy(items: TreeItem[]): TreeNode[] {
  const root: TreeNode[] = []
  const nodeMap = new Map<string, TreeNode>()

  const getOrCreateFolder = (folderPath: string): TreeNode => {
    const existing = nodeMap.get(folderPath)
    if (existing) return existing

    const slashIndex = folderPath.lastIndexOf('/')
    const name = slashIndex === -1 ? folderPath : folderPath.slice(slashIndex + 1)
    const node: TreeNode = {
      name,
      path: folderPath,
      type: 'tree',
      size: null,
      children: [],
    }
    nodeMap.set(folderPath, node)

    if (slashIndex === -1) {
      root.push(node)
    } else {
      const parentPath = folderPath.slice(0, slashIndex)
      getOrCreateFolder(parentPath).children.push(node)
    }
    return node
  }

  for (const item of items) {
    if (item.type === 'tree') {
      getOrCreateFolder(item.path)
      continue
    }

    const slashIndex = item.path.lastIndexOf('/')
    const fileNode: TreeNode = {
      name: item.name,
      path: item.path,
      type: 'blob',
      size: item.size,
      children: [],
    }
    if (slashIndex === -1) {
      root.push(fileNode)
    } else {
      getOrCreateFolder(item.path.slice(0, slashIndex)).children.push(fileNode)
    }
  }

  const sortNodes = (nodes: TreeNode[]): TreeNode[] => {
    nodes.sort((a, b) => {
      if (a.type !== b.type) return a.type === 'tree' ? -1 : 1
      return a.name.localeCompare(b.name, undefined, { sensitivity: 'base' })
    })
    for (const node of nodes) {
      if (node.children.length > 0) sortNodes(node.children)
    }
    return nodes
  }

  return sortNodes(root)
}

function getFileIcon(filename: string) {
  const lower = filename.toLowerCase()
  if (lower.endsWith('.json') || lower.endsWith('.yaml') || lower.endsWith('.yml') || lower.endsWith('.toml')) {
    return <FileJson className="h-4 w-4 shrink-0 text-amber-400" />
  }
  if (
    lower.endsWith('.py') ||
    lower.endsWith('.js') ||
    lower.endsWith('.jsx') ||
    lower.endsWith('.ts') ||
    lower.endsWith('.tsx') ||
    lower.endsWith('.java') ||
    lower.endsWith('.c') ||
    lower.endsWith('.cpp') ||
    lower.endsWith('.h') ||
    lower.endsWith('.hpp') ||
    lower.endsWith('.go') ||
    lower.endsWith('.rs')
  ) {
    return <FileCode2 className="h-4 w-4 shrink-0 text-sky-400" />
  }
  if (lower.endsWith('.md') || lower.endsWith('.txt') || lower === 'license') {
    return <FileText className="h-4 w-4 shrink-0 text-slate-400" />
  }
  return <FileType className="h-4 w-4 shrink-0 text-slate-500" />
}

export default function RepositoryExplorer({
  tree,
  loading,
  selectedPath,
  onSelectFile,
}: RepositoryExplorerProps) {
  const [expanded, setExpanded] = useState<Set<string>>(() => new Set())
  const [filterText, setFilterText] = useState('')

  const trimmedFilter = filterText.trim().toLowerCase()

  const nodes = useMemo(() => {
    if (!tree) return []
    const items = trimmedFilter
      ? tree.items.filter(
          (item) =>
            item.type === 'blob' && item.path.toLowerCase().includes(trimmedFilter),
        )
      : tree.items
    return buildHierarchy(items)
  }, [tree, trimmedFilter])

  const toggleFolder = (path: string) => {
    setExpanded((prev) => {
      const next = new Set(prev)
      if (next.has(path)) {
        next.delete(path)
      } else {
        next.add(path)
      }
      return next
    })
  }

  const renderNode = (node: TreeNode, depth: number) => {
    if (node.type === 'tree') {
      const isOpen = trimmedFilter.length > 0 || expanded.has(node.path)
      return (
        <div key={node.path}>
          <button
            type="button"
            onClick={() => toggleFolder(node.path)}
            style={{ paddingLeft: `${depth * 14 + 10}px` }}
            className="flex w-full items-center gap-1.5 rounded-md py-1.5 pr-2 text-left text-xs font-medium text-slate-300 transition hover:bg-slate-800/80 hover:text-white cursor-pointer"
          >
            {isOpen ? (
              <ChevronDown className="h-3.5 w-3.5 shrink-0 text-slate-500" />
            ) : (
              <ChevronRight className="h-3.5 w-3.5 shrink-0 text-slate-500" />
            )}
            {isOpen ? (
              <FolderOpen className="h-4 w-4 shrink-0 text-indigo-400" />
            ) : (
              <Folder className="h-4 w-4 shrink-0 text-indigo-400/80" />
            )}
            <span className="truncate">{node.name}</span>
          </button>
          {isOpen && node.children.map((child) => renderNode(child, depth + 1))}
        </div>
      )
    }

    const isSelected = selectedPath === node.path
    return (
      <button
        key={node.path}
        type="button"
        onClick={() => onSelectFile(node.path)}
        style={{ paddingLeft: `${depth * 14 + 28}px` }}
        title={node.path}
        className={`flex w-full items-center gap-2 rounded-md py-1.5 pr-2 text-left text-xs transition cursor-pointer ${
          isSelected
            ? 'bg-indigo-600/20 text-indigo-200 font-medium ring-1 ring-inset ring-indigo-500/40'
            : 'text-slate-400 hover:bg-slate-800/70 hover:text-slate-100'
        }`}
      >
        {getFileIcon(node.name)}
        <span className="truncate">{node.name}</span>
      </button>
    )
  }

  return (
    <aside className="flex h-[580px] flex-col rounded-xl border border-slate-800 bg-slate-900/70">
      <div className="border-b border-slate-800 p-3.5">
        <div className="flex items-center justify-between">
          <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
            Repository Explorer
          </h3>
          {tree && (
            <span className="text-[11px] text-slate-500">
              {tree.items.filter((i) => i.type === 'blob').length} files
            </span>
          )}
        </div>

        <div className="relative mt-2.5">
          <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-500" />
          <input
            type="text"
            value={filterText}
            onChange={(event) => setFilterText(event.target.value)}
            placeholder="Filter files..."
            disabled={!tree || loading}
            aria-label="Filter repository files"
            className="w-full rounded-md border border-slate-800 bg-slate-950 py-1.5 pl-8 pr-2.5 text-xs text-slate-200 placeholder:text-slate-500 focus:border-indigo-500 focus:outline-none disabled:opacity-50"
          />
        </div>
      </div>

      {(tree?.truncated || tree?.limit_reached) && (
        <div className="flex items-start gap-2 border-b border-amber-500/20 bg-amber-500/10 px-3 py-2 text-[11px] text-amber-200">
          <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-400" />
          <span>
            Large repository detected. Showing a limited subset of files.
          </span>
        </div>
      )}

      <div className="flex-1 overflow-y-auto p-2">
        {loading ? (
          <div className="flex h-full flex-col items-center justify-center gap-2 text-xs text-slate-400">
            <Loader2 className="h-5 w-5 animate-spin text-indigo-400" />
            <span>Loading file tree...</span>
          </div>
        ) : !tree || nodes.length === 0 ? (
          <div className="flex h-full flex-col items-center justify-center px-4 text-center text-xs text-slate-500">
            {trimmedFilter
              ? 'No files match your filter.'
              : 'No files available to display.'}
          </div>
        ) : (
          <div className="space-y-0.5">{nodes.map((node) => renderNode(node, 0))}</div>
        )}
      </div>
    </aside>
  )
}
