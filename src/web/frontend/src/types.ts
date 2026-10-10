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
  is_busy?: boolean
}

export interface MemoryMetrics {
  index_lines: number
  user_lines: number
  docs_count: number
}

export interface ModelReasoningInfo {
  supported?: boolean
  mandatory?: boolean
  supported_efforts?: string[]
  default_effort?: string | null
  default_enabled?: boolean | null
}

export interface ModelInfo {
  name: string
  label?: string
  size?: string
  family?: string
  quantization?: string
  backend?: string
  context_length?: number
  supports_tools?: boolean
  reasoning?: ModelReasoningInfo | null
}

export interface SystemInfo {
  model: string
  workspace: string
  workspace_name: string
  tools: string[]
  skills: string[]
  disabled_tools?: string[]
  disabled_skills?: string[]
  murmurs: string[]
  memory: MemoryMetrics
}

export interface ToolExecutionLog {
  name: string
  target: string
  status: 'running' | 'success' | 'error'
  timestamp?: string
}

export type ServerEvent = ({ seq?: number } & (
  | {
      type: 'session_init'
      session_id: string
      model: string
      backend?: string
      context_window?: number
      max_output_tokens?: number
      commands?: SlashCommandDef[]
      memory?: MemoryMetrics
      tools?: string[]
      skills?: string[]
      disabled_tools?: string[]
      disabled_skills?: string[]
      is_busy?: boolean
      seq?: number
      turns?: Turn[]
      status?: StatusState
      tool_budget?: ToolBudgetState
      skill?: string
      reasoning_effort?: string
    }
  | { type: 'user_message'; turn_number: number; content: string }
  | { type: 'approval_resolved'; tool_call_id: string; decision: 'approved' | 'rejected' }
  | { type: 'session_closing' }
  | { type: 'model_changed'; model: string; backend?: string; reasoning_effort?: string; context_window?: number; max_output_tokens?: number }
  | { type: 'capabilities_updated'; disabled_tools: string[]; disabled_skills: string[] }
  | { type: 'block_start'; title: string; kind: string; style: string }
  | { type: 'chunk'; text: string }
  | { type: 'block_end' }
  | { type: 'tool_start'; tool_call_id: string; name: string; target: string }
  | { type: 'tool_stdout'; tool_call_id: string; text: string }
  | { type: 'tool_end'; name: string; target: string; status: string; tool_call_id: string; tps?: number; elapsed_ms?: number }
  | { type: 'turn_start'; turn_number: number }
  | { type: 'turn_response'; content: string; title: string; next_steps: string[]; tps?: number; telemetry?: Record<string, unknown> }
  | { type: 'turn_complete' }
  | { type: 'work_group_end' }
  | { type: 'notice'; text: string; level: 'info' | 'warning' | 'error' }
  | { type: 'status'; state?: string; tps?: number; ctx_pct?: number; memory?: MemoryMetrics }
  | { type: 'tool_budget'; used: number; total: number }
  | { type: 'set_turn'; turn_id: string; skill: string }
  | { type: 'telemetry'; telemetry: Record<string, unknown> }
  | { type: 'clear_timeline' }
  | { type: 'toggle_sidebar' }
  | { type: 'error'; text: string }
  | {
      type: 'approval_request'
      tool_call_id: string
      name: string
      target: string
      arguments: Record<string, unknown>
      diff?: string
    }
  | {
      type: 'turn_rollback'
      target_turn: number
      turns?: Turn[]
      reverted_files?: string[]
    }
))

// ── Client → Server Messages ────────────────────────────────────────────

export type ClientMessage =
  | { type: 'user_message'; content: string }
  | { type: 'command'; command: string }
  | { type: 'abort' }
  | { type: 'rollback_turn'; turn_number: number }
  | { type: 'select_model'; model: string; backend?: string; reasoning_effort?: string; context_window?: number; max_output_tokens?: number }
  | { type: 'toggle_tool'; name: string; enabled: boolean }
  | { type: 'toggle_all_tools'; enabled: boolean }
  | { type: 'toggle_skill'; name: string; enabled: boolean }
  | { type: 'toggle_all_skills'; enabled: boolean; skills?: string[] }
  | {
      type: 'approval_response'
      tool_call_id: string
      decision: 'approve' | 'reject'
    }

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

export interface ToolApprovalInfo {
  arguments: Record<string, unknown>
  // Legacy canonical history proves execution, not whether approval was granted.
  decision: 'pending' | 'approved' | 'rejected' | 'unknown'
  diff?: string
}

export interface ToolBlock {
  kind: 'tool'
  toolCallId: string
  name: string
  target: string
  stdout: string
  status: 'running' | 'success' | 'error'
  approval?: ToolApprovalInfo
  tps?: number
  elapsedMs?: number
}

export interface NoticeBlock {
  kind: 'notice'
  text: string
  level: 'info' | 'warning' | 'error'
}

export type Block =
  | ThinkingBlock
  | AgentBlock
  | ToolBlock
  | NoticeBlock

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
    tps?: number
    telemetry?: {
      duration?: number
      completion_tokens?: number
      prompt_tokens?: number
      tps?: number
      [key: string]: unknown
    }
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
  lastEventSeq: number
  model: string
  backend?: string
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
  tools: string[]
  skills: string[]
  disabledTools: string[]
  disabledSkills: string[]
  reasoningEffort?: string
}

// ── Reducer Actions ─────────────────────────────────────────────────────

export type SessionAction =
  | {
      type: 'CONNECTED'
      sessionId: string
      model: string
      backend?: string
      commands?: SlashCommandDef[]
      memory?: MemoryMetrics
      tools?: string[]
      skills?: string[]
      disabledTools?: string[]
      disabledSkills?: string[]
    }
  | { type: 'DISCONNECTED' }
  | { type: 'USER_MESSAGE'; content: string }
  | { type: 'SERVER_EVENT'; event: ServerEvent }
  | { type: 'LOAD_SESSION'; sessionId: string; turns: Turn[]; isBusy?: boolean }
  | { type: 'CLEAR_TIMELINE' }
  | { type: 'SET_COMMANDS'; commands: SlashCommandDef[] }
  | { type: 'SET_MODE'; mode: 'agent' | 'chat' | 'plan' }
  | { type: 'SET_MEMORY'; memory: MemoryMetrics }
  | { type: 'SET_SKILL'; skill: string }
  | { type: 'SET_MODEL'; model: string; backend?: string }
  | {
      type: 'SET_CAPABILITIES'
      disabledTools: string[]
      disabledSkills: string[]
      tools?: string[]
      skills?: string[]
    }
  | { type: 'TOGGLE_TOOL'; name: string; enabled: boolean }
  | { type: 'TOGGLE_ALL_TOOLS'; enabled: boolean }
  | { type: 'TOGGLE_SKILL'; name: string; enabled: boolean }
  | { type: 'TOGGLE_ALL_SKILLS'; enabled: boolean }
  | {
      type: 'RESOLVE_APPROVAL'
      toolCallId: string
      decision: 'approved' | 'rejected'
    }
  | { type: 'ROLLBACK_TURN'; targetTurn: number }
