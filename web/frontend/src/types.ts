// Citrine Web UI — Type Definitions
// Maps directly to the JSON event protocol in web/bridge.py

// ── Server → Client Events ─────────────────────────────────────────────

export type ServerEvent =
  | { type: 'session_init'; session_id: string; model: string }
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
}

// ── Reducer Actions ─────────────────────────────────────────────────────

export type SessionAction =
  | { type: 'CONNECTED'; sessionId: string; model: string }
  | { type: 'DISCONNECTED' }
  | { type: 'USER_MESSAGE'; content: string }
  | { type: 'SERVER_EVENT'; event: ServerEvent }
