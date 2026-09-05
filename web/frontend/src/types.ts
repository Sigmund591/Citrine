// Citrine Web UI — Type Definitions
// Maps directly to the JSON event protocol in web/bridge.py

// ── Server → Client Events ─────────────────────────────────────────────

export interface SlashCommandDef {
  name: string
  description: string
  aliases: string[]
}

export interface SessionItemInfo {
  id: string
  title: string
  relative_time: string
  turn_count: number
  created_at: string
}

export interface MemoryMetrics {
  index_lines: number
  user_lines: number
  docs_count: number
}

export interface SystemInfo {
  model: string
  workspace: string
  workspace_name: string
  tools: string[]
  skills: string[]
  murmurs: string[]
  memory: MemoryMetrics
}

export interface ToolExecutionLog {
  name: string
  target: string
  status: 'running' | 'success' | 'error'
  timestamp?: string
}

export type ServerEvent =
  | { type: 'session_init'; session_id: string; model: string; commands?: SlashCommandDef[]; memory?: MemoryMetrics }
  | { type: 'block_start'; title: string; kind: string; style: string }
  | { type: 'chunk'; text: string }
  | { type: 'block_end' }
  | { type: 'tool_start'; tool_call_id: string; name: string; target: string }
  | { type: 'tool_stdout'; tool_call_id: string; text: string }
  | { type: 'tool_end'; name: string; target: string; status: string; tool_call_id: string }
  | { type: 'turn_start'; turn_number: number }
  | { type: 'turn_response'; content: string; title: string; next_steps: string[] }
  | { type: 'turn_complete' }
  | { type: 'work_group_end' }
  | { type: 'notice'; text: string; level: 'info' | 'warning' | 'error' }
  | { type: 'status'; state?: string; tps?: number; ctx_pct?: number }
  | { type: 'tool_budget'; used: number; total: number }
  | { type: 'set_turn'; turn_id: string; skill: string }
  | { type: 'telemetry'; telemetry: Record<string, unknown> }
  | { type: 'directory_tree'; path: string; content: string }
  | { type: 'clear_timeline' }
  | { type: 'toggle_sidebar' }
  | { type: 'error'; text: string }

// ── Client → Server Messages ────────────────────────────────────────────

export type ClientMessage =
  | { type: 'user_message'; content: string }
  | { type: 'command'; command: string }
  | { type: 'abort' }

// ── UI State Model ──────────────────────────────────────────────────────

export interface ThinkingBlock {
  kind: 'thinking'
  title: string
  content: string
  finalized: boolean
}

export interface AgentBlock {
  kind: 'agent'
  title: string
  style: string
  content: string
  finalized: boolean
}

export interface ToolBlock {
  kind: 'tool'
  toolCallId: string
  name: string
  target: string
  stdout: string
  status: 'running' | 'success' | 'error'
}

export interface NoticeBlock {
  kind: 'notice'
  text: string
  level: 'info' | 'warning' | 'error'
}

export interface DirectoryTreeBlock {
  kind: 'directory_tree'
  path: string
  content: string
}

export type Block = ThinkingBlock | AgentBlock | ToolBlock | NoticeBlock | DirectoryTreeBlock

export interface WorkGroup {
  blocks: Block[]
  finalized: boolean
}

export interface Turn {
  turnNumber: number
  userMessage: string
  workGroup: WorkGroup
  response: {
    content: string
    title: string
    nextSteps: string[]
  } | null
}

export interface StatusState {
  state: string
  tps: number
  ctxPct: number
}

export interface ToolBudgetState {
  used: number
  total: number
}

export interface SessionState {
  sessionId: string | null
  model: string
  turns: Turn[]
  status: StatusState
  toolBudget: ToolBudgetState
  connected: boolean
  agentBusy: boolean
  commands: SlashCommandDef[]
  activeMode: 'agent' | 'chat' | 'plan'
  skill: string
  memory: MemoryMetrics
  recentTools: ToolExecutionLog[]
}

// ── Reducer Actions ─────────────────────────────────────────────────────

export type SessionAction =
  | { type: 'CONNECTED'; sessionId: string; model: string; commands?: SlashCommandDef[]; memory?: MemoryMetrics }
  | { type: 'DISCONNECTED' }
  | { type: 'USER_MESSAGE'; content: string }
  | { type: 'SERVER_EVENT'; event: ServerEvent }
  | { type: 'LOAD_SESSION'; sessionId: string; turns: Turn[] }
  | { type: 'CLEAR_TIMELINE' }
  | { type: 'SET_COMMANDS'; commands: SlashCommandDef[] }
  | { type: 'SET_MODE'; mode: 'agent' | 'chat' | 'plan' }
  | { type: 'SET_MEMORY'; memory: MemoryMetrics }
  | { type: 'SET_SKILL'; skill: string }
