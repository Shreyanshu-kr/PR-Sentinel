export interface HealthResponse {
  status: string
  service: string
  version: string
  environment: string
  timestamp: string
}

export interface RepositoryInfo {
  name: string
  owner: string
  full_name: string
  description: string | null
  stars: number
  forks: number
  language: string | null
  default_branch: string
  html_url: string
  updated_at: string | null
  visibility: string | null
  is_private: boolean
}

export interface TreeItem {
  path: string
  name: string
  type: 'blob' | 'tree'
  size: number | null
}

export interface RepositoryTreeResponse {
  owner: string
  repo: string
  default_branch: string
  truncated: boolean
  limit_reached: boolean
  total_items: number
  ignored_items: number
  items: TreeItem[]
}

export interface FileContentResponse {
  owner: string
  repo: string
  branch: string
  path: string
  name: string
  size: number
  language: string
  encoding: string
  is_binary: boolean
  content: string | null
  message: string | null
}
