// Citrine Web UI — State Reducer
// Processes server events into the Turn/Block model.
// Mirrors the message handler logic in src/tui/mixins/message_handlers_mixin.py

import type { SessionState, SessionAction, ServerEvent, Turn, Block } from './types'

// Mirrors _RE_LEAKED_FINAL_ANSWER in src/web/reconstruction.py.
const LEAKED_FINAL_ANSWER =
  /^\s*(?:<final_answer\b|```\s*final_answer\b|<tool_call>[\s\S]*?final_answer|\{\s*"(?:name"\s*:\s*"final_answer"|content"|next_steps"))/i

export const initialState: SessionState = {
  sessionId: null,
  lastEventSeq: -1,
  model: 'Citrine',
  backend: 'ollama',
  turns: [],
  status: { state: 'Disconnected', tps: 0, ctxPct: 0 },
  toolBudget: { used: 0, total: 15 },
  connected: false,
  agentBusy: false,
  commands: [],
  activeMode: 'agent',
  skill: '—',
  memory: { index_lines: 0, user_lines: 0, docs_count: 0 },
  recentTools: [],
  tools: [],
  skills: [],
  disabledTools: [],
  disabledSkills: [],
  reasoningEffort: undefined,
}

function createEmptyTurn(turnNumber: number, userMessage: string): Turn {
  return {
    turnNumber,
    userMessage,
    workGroup: { blocks: [], finalized: false },
    response: null,
  }
}

function getCurrentTurn(state: SessionState): Turn | null {
  return state.turns.length > 0 ? state.turns[state.turns.length - 1] : null
}

function updateCurrentTurn(state: SessionState, updater: (turn: Turn) => Turn): SessionState {
  if (state.turns.length === 0) return state
  const turns = [...state.turns]
  turns[turns.length - 1] = updater(turns[turns.length - 1])
  return { ...state, turns }
}

function appendBlock(state: SessionState, block: Block): SessionState {
  if (state.turns.length === 0) {
    const initialTurn = createEmptyTurn(1, '')
    return {
      ...state,
      turns: [{
        ...initialTurn,
        workGroup: { ...initialTurn.workGroup, blocks: [block] },
      }],
    }
  }
  return updateCurrentTurn(state, (turn) => ({
    ...turn,
    workGroup: {
      ...turn.workGroup,
      blocks: [...turn.workGroup.blocks, block],
    },
  }))
}

function updateLastBlock<K extends Block['kind']>(
  state: SessionState,
  kind: K,
  updater: (block: Extract<Block, { kind: K }>) => Extract<Block, { kind: K }>,
): SessionState {
  return updateCurrentTurn(state, (turn) => {
    const blocks = [...turn.workGroup.blocks]
    for (let i = blocks.length - 1; i >= 0; i--) {
      if (blocks[i].kind === kind) {
        blocks[i] = updater(blocks[i] as Extract<Block, { kind: K }>)
        break
      }
    }
    return { ...turn, workGroup: { ...turn.workGroup, blocks } }
  })
}

function handleServerEvent(state: SessionState, event: ServerEvent): SessionState {
  switch (event.type) {
    case 'session_init': {
      const isBusy = event.is_busy ?? false
      return {
        ...state,
        sessionId: event.session_id,
        turns: event.turns ?? [],
        lastEventSeq: event.seq ?? -1,
        toolBudget: event.tool_budget ?? initialState.toolBudget,
        skill: event.skill ?? initialState.skill,
        recentTools: (event.turns ?? []).flatMap(t => t.workGroup.blocks.flatMap(b =>
          b.kind === 'tool' ? [{ name: b.name, target: b.target, status: b.status }] : [],
        )).reverse().slice(0, 15),
        model: event.model,
        backend: event.backend || state.backend || 'ollama',
        commands: event.commands || state.commands,
        memory: event.memory || state.memory,
        tools: event.tools ? event.tools.filter((t) => t !== 'final_answer') : state.tools,
        skills: event.skills || state.skills,
        disabledTools: event.disabled_tools || state.disabledTools,
        disabledSkills: event.disabled_skills || state.disabledSkills,
        reasoningEffort: event.reasoning_effort !== undefined ? event.reasoning_effort : state.reasoningEffort,
        connected: true,
        agentBusy: isBusy,
        status: event.status ?? { ...initialState.status, state: isBusy ? 'Working' : 'Idle' },
      }
    }

    case 'user_message': {
      const existing = state.turns.some(t => t.turnNumber === event.turn_number)
      return {
        ...state,
        agentBusy: true,
        turns: existing
          ? state.turns.map(t => t.turnNumber === event.turn_number ? { ...t, userMessage: event.content } : t)
          : [...state.turns, createEmptyTurn(event.turn_number, event.content)],
      }
    }

    case 'approval_resolved':
      return updateCurrentTurn(state, turn => ({
        ...turn,
        workGroup: { ...turn.workGroup, blocks: turn.workGroup.blocks.map(b =>
          b.kind === 'tool' && b.toolCallId === event.tool_call_id && b.approval
            ? { ...b, approval: { ...b.approval, decision: event.decision } } : b,
        ) },
      }))

    case 'session_closing':
      return { ...state, connected: false, agentBusy: false, status: { ...state.status, state: 'Disconnected' } }

    case 'model_changed':
      return {
        ...state,
        model: event.model,
        backend: event.backend || state.backend,
        reasoningEffort: event.reasoning_effort !== undefined ? event.reasoning_effort : state.reasoningEffort,
      }

    case 'capabilities_updated':
      return {
        ...state,
        disabledTools: event.disabled_tools,
        disabledSkills: event.disabled_skills,
      }

    case 'clear_timeline':
      return {
        ...state,
        turns: [],
        agentBusy: false,
      }

    case 'turn_rollback': {
      const newTurns = event.turns ?? state.turns.filter((t) => t.turnNumber < event.target_turn)
      return {
        ...state,
        turns: newTurns,
        agentBusy: false,
      }
    }

    case 'toggle_sidebar':
      return state

    case 'turn_start': {
      const exists = state.turns.some((t) => t.turnNumber === event.turn_number)
      if (!exists && event.turn_number) {
        return {
          ...state,
          turns: [...state.turns, createEmptyTurn(event.turn_number, '')],
          agentBusy: true,
        }
      }
      return { ...state, agentBusy: true }
    }

    case 'block_start': {
      if (event.kind === 'thinking') {
        return appendBlock(state, {
          kind: 'thinking',
          title: event.title,
          content: '',
          finalized: false,
        })
      }
      return appendBlock(state, {
        kind: 'agent',
        title: event.title,
        style: event.style,
        content: '',
        finalized: false,
      })
    }

    case 'chunk': {
      const turn = getCurrentTurn(state)
      if (!turn) return state
      const blocks = turn.workGroup.blocks
      const lastBlock = blocks[blocks.length - 1]
      if (!lastBlock) return state

      if (lastBlock.kind === 'thinking') {
        return updateLastBlock(state, 'thinking', (b) => ({
          ...b,
          content: b.content + event.text,
        }))
      }
      if (lastBlock.kind === 'agent') {
        return updateLastBlock(state, 'agent', (b) => ({
          ...b,
          content: b.content + event.text,
        }))
      }
      return state
    }

    case 'block_end': {
      const turn = getCurrentTurn(state)
      if (!turn) return state
      const blocks = turn.workGroup.blocks
      const lastBlock = blocks[blocks.length - 1]
      if (!lastBlock) return state

      // If empty block streamed without content, discard it (mirrors TUI stream.remove())
      if ((lastBlock.kind === 'agent' || lastBlock.kind === 'thinking') && !lastBlock.content.trim()) {
        return updateCurrentTurn(state, (t) => ({
          ...t,
          workGroup: {
            ...t.workGroup,
            blocks: t.workGroup.blocks.slice(0, -1),
          },
        }))
      }

      if (lastBlock.kind === 'thinking') {
        return updateLastBlock(state, 'thinking', (b) => ({
          ...b,
          finalized: true,
        }))
      }
      if (lastBlock.kind === 'agent') {
        return updateLastBlock(state, 'agent', (b) => ({
          ...b,
          finalized: true,
        }))
      }
      return state
    }

    case 'tool_start': {
      const newToolLog = {
        name: event.name,
        target: event.target,
        status: 'running' as const,
        timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' }),
      }
      const updatedRecent = [newToolLog, ...state.recentTools.slice(0, 14)]

      const turn = getCurrentTurn(state)
      const existingTool = turn?.workGroup.blocks.some(
        (b) => b.kind === 'tool' && b.toolCallId === event.tool_call_id,
      )

      if (existingTool) {
        const nextState = updateCurrentTurn(state, (t) => {
          const blocks = t.workGroup.blocks.map((b) =>
            b.kind === 'tool' && b.toolCallId === event.tool_call_id
              ? { ...b, name: event.name, target: event.target || b.target }
              : b,
          )
          return { ...t, workGroup: { ...t.workGroup, blocks } }
        })
        return {
          ...nextState,
          recentTools: updatedRecent,
        }
      }

      const nextState = appendBlock(state, {
        kind: 'tool',
        toolCallId: event.tool_call_id,
        name: event.name,
        target: event.target,
        stdout: '',
        status: 'running',
      })
      return {
        ...nextState,
        recentTools: updatedRecent,
      }
    }

    case 'tool_stdout': {
      return updateCurrentTurn(state, (turn) => {
        const blocks = turn.workGroup.blocks.map((b) =>
          b.kind === 'tool' && b.toolCallId === event.tool_call_id
            ? { ...b, stdout: b.stdout + event.text }
            : b,
        )
        return { ...turn, workGroup: { ...turn.workGroup, blocks } }
      })
    }

    case 'tool_end': {
      let matchedRecent = false
      const updatedRecent = state.recentTools.map((t) => {
        if (!matchedRecent && t.name === event.name && t.status === 'running') {
          matchedRecent = true
          return { ...t, status: (event.status === 'success' ? 'success' : 'error') as 'success' | 'error' }
        }
        return t
      })
      const nextState = updateCurrentTurn(state, (turn) => {
        let toolMatched = false
        const toolPatch = {
          status: event.status === 'success' ? ('success' as const) : ('error' as const),
          ...(event.tps !== undefined ? { tps: event.tps } : {}),
          ...(event.elapsed_ms !== undefined ? { elapsedMs: event.elapsed_ms } : {}),
        }
        const blocks = turn.workGroup.blocks.map((b) => {
          if (b.kind === 'tool' && event.tool_call_id && b.toolCallId === event.tool_call_id) {
            toolMatched = true
            return { ...b, ...toolPatch }
          }
          return b
        })
        if (!toolMatched) {
          for (let i = blocks.length - 1; i >= 0; i--) {
            const b = blocks[i]
            if (b.kind === 'tool' && b.name === event.name && b.status === 'running') {
              blocks[i] = { ...b, ...toolPatch }
              break
            }
          }
        }
        return { ...turn, workGroup: { ...turn.workGroup, blocks } }
      })
      return {
        ...nextState,
        recentTools: updatedRecent,
      }
    }

    case 'approval_request': {
      const turn = getCurrentTurn(state)
      const hasMatchingTool = turn?.workGroup.blocks.some(
        (b) => b.kind === 'tool' && b.toolCallId === event.tool_call_id,
      )

      if (hasMatchingTool) {
        return updateCurrentTurn(state, (t) => {
          const blocks = t.workGroup.blocks.map((b) =>
            b.kind === 'tool' && b.toolCallId === event.tool_call_id
              ? {
                  ...b,
                  name: event.name,
                  target: event.target || b.target,
                  approval: {
                    arguments: event.arguments,
                    decision: 'pending' as const,
                    diff: event.diff,
                  },
                }
              : b,
          )
          return { ...t, workGroup: { ...t.workGroup, blocks } }
        })
      }

      return appendBlock(state, {
        kind: 'tool',
        toolCallId: event.tool_call_id,
        name: event.name,
        target: event.target,
        stdout: '',
        status: 'running',
        approval: {
          arguments: event.arguments,
          decision: 'pending',
          diff: event.diff,
        },
      })
    }

    case 'turn_response':
      return updateCurrentTurn(state, (turn) => {
        const trimmedResponse = event.content.trim()
        const blocks = turn.workGroup.blocks.filter((b) => {
          if (b.kind !== 'agent') return true
          const trimmedBlock = b.content.trim()
          if (trimmedBlock === trimmedResponse) return false
          // Strip a final_answer call that leaked into an agent block, but keep prose that merely mentions it
          if (LEAKED_FINAL_ANSWER.test(trimmedBlock)) return false
          return true
        })
        return {
          ...turn,
          workGroup: { ...turn.workGroup, blocks, finalized: true },
          response: {
            content: event.content,
            title: event.title,
            nextSteps: event.next_steps || [],
            ...(event.tps !== undefined ? { tps: event.tps } : {}),
            ...(event.telemetry !== undefined ? { telemetry: event.telemetry } : {}),
          },
        }
      })

    case 'turn_complete': {
      const updatedRecent = state.recentTools.map((t) =>
        t.status === 'running' ? { ...t, status: 'error' as const } : t,
      )
      const nextState = updateCurrentTurn(state, (turn) => {
        const blocks = turn.workGroup.blocks.map((b) => {
          if (b.kind === 'tool') {
            const nextStatus = b.status === 'running' ? ('error' as const) : b.status
            const nextApproval =
              b.approval && b.approval.decision === 'pending'
                ? { ...b.approval, decision: 'rejected' as const }
                : b.approval
            return { ...b, status: nextStatus, approval: nextApproval }
          }
          if (b.kind === 'agent' || b.kind === 'thinking') {
            return { ...b, finalized: true }
          }
          return b
        })
        return { ...turn, workGroup: { ...turn.workGroup, blocks, finalized: true } }
      })
      return {
        ...nextState,
        recentTools: updatedRecent,
        agentBusy: false,
        status: { ...state.status, state: 'Idle' },
      }
    }

    case 'work_group_end':
      return updateCurrentTurn(state, (turn) => ({
        ...turn,
        workGroup: { ...turn.workGroup, finalized: true },
      }))

    case 'notice':
      return appendBlock(state, {
        kind: 'notice',
        text: event.text,
        level: event.level,
      })

    case 'status': {
      const newStatus = { ...state.status }
      if (event.state !== undefined) newStatus.state = event.state
      if (event.tps !== undefined) newStatus.tps = event.tps
      if (event.ctx_pct !== undefined) newStatus.ctxPct = event.ctx_pct
      return {
        ...state,
        status: newStatus,
        ...(event.memory ? { memory: event.memory } : {}),
        ...(event.state?.toLowerCase() === 'idle' ? { agentBusy: false } : {}),
      }
    }

    case 'tool_budget':
      return { ...state, toolBudget: { used: event.used, total: event.total } }

    case 'telemetry': {
      const tel = event.telemetry
      const newStatus = { ...state.status }
      if (typeof tel.tps === 'number') newStatus.tps = tel.tps
      return { ...state, status: newStatus }
    }

    case 'error':
      return appendBlock(state, {
        kind: 'notice',
        text: event.text,
        level: 'error',
      })

    case 'set_turn':
      return {
        ...state,
        skill: event.skill || state.skill,
      }

    default:
      return state
  }
}

export function sessionReducer(state: SessionState, action: SessionAction): SessionState {
  switch (action.type) {
    case 'CONNECTED':
      return {
        ...state,
        connected: true,
        sessionId: action.sessionId,
        model: action.model,
        backend: action.backend || state.backend || 'ollama',
        commands: action.commands || state.commands,
        memory: action.memory || state.memory,
        tools: action.tools ? action.tools.filter((t) => t !== 'final_answer') : state.tools,
        skills: action.skills || state.skills,
        disabledTools: action.disabledTools || state.disabledTools,
        disabledSkills: action.disabledSkills || state.disabledSkills,
        status: { ...state.status, state: 'Idle' },
      }

    case 'DISCONNECTED':
      return {
        ...state,
        connected: false,
        agentBusy: false,
        status: { ...state.status, state: 'Disconnected' },
      }

    case 'USER_MESSAGE': {
      const turnNumber = Math.max(0, ...state.turns.map(t => t.turnNumber)) + 1
      const newTurn = createEmptyTurn(turnNumber, action.content)
      return {
        ...state,
        turns: [...state.turns, newTurn],
        agentBusy: true,
      }
    }

    case 'LOAD_SESSION': {
      const isBusy = action.isBusy ?? (action.turns.length > 0 && !action.turns[action.turns.length - 1].response)
      return {
        ...state,
        sessionId: action.sessionId,
        turns: action.turns,
        agentBusy: isBusy,
        status: isBusy ? { ...state.status, state: 'Working' } : state.status,
      }
    }

    case 'CLEAR_TIMELINE':
      return {
        ...state,
        turns: [],
        agentBusy: false,
      }

    case 'ROLLBACK_TURN':
      return {
        ...state,
        turns: state.turns.filter((t) => t.turnNumber < action.targetTurn),
        agentBusy: false,
      }

    case 'SET_COMMANDS':
      return {
        ...state,
        commands: action.commands,
      }

    case 'SET_MODE':
      return {
        ...state,
        activeMode: action.mode,
      }

    case 'SET_MEMORY':
      return {
        ...state,
        memory: action.memory,
      }

    case 'SET_SKILL':
      return {
        ...state,
        skill: action.skill,
      }

    case 'SET_MODEL':
      return {
        ...state,
        model: action.model,
        backend: action.backend || state.backend,
      }

    case 'SET_CAPABILITIES':
      return {
        ...state,
        disabledTools: action.disabledTools,
        disabledSkills: action.disabledSkills,
        ...(action.tools ? { tools: action.tools.filter((t) => t !== 'final_answer') } : {}),
        ...(action.skills ? { skills: action.skills } : {}),
      }

    case 'TOGGLE_TOOL': {
      const isCurrentlyDisabled = state.disabledTools.includes(action.name)
      let nextDisabled: string[]
      if (action.enabled) {
        nextDisabled = state.disabledTools.filter((t) => t !== action.name)
      } else {
        nextDisabled = isCurrentlyDisabled ? state.disabledTools : [...state.disabledTools, action.name]
      }
      return { ...state, disabledTools: nextDisabled }
    }

    case 'TOGGLE_ALL_TOOLS': {
      return {
        ...state,
        disabledTools: action.enabled ? [] : [...state.tools.filter((t) => t !== 'final_answer')],
      }
    }

    case 'TOGGLE_SKILL': {
      const isCurrentlyDisabled = state.disabledSkills.includes(action.name)
      let nextDisabled: string[]
      if (action.enabled) {
        nextDisabled = state.disabledSkills.filter((s) => s !== action.name)
      } else {
        nextDisabled = isCurrentlyDisabled ? state.disabledSkills : [...state.disabledSkills, action.name]
      }
      return { ...state, disabledSkills: nextDisabled }
    }

    case 'TOGGLE_ALL_SKILLS': {
      return {
        ...state,
        disabledSkills: action.enabled ? [] : [...state.skills],
      }
    }

    case 'RESOLVE_APPROVAL':
      return updateCurrentTurn(state, (turn) => {
        const blocks = turn.workGroup.blocks.map((b) => {
          if (b.kind === 'tool' && b.toolCallId === action.toolCallId) {
            return {
              ...b,
              approval: b.approval
                ? { ...b.approval, decision: action.decision }
                : { arguments: {}, decision: action.decision },
            }
          }
          return b
        })
        return { ...turn, workGroup: { ...turn.workGroup, blocks } }
      })

    case 'SERVER_EVENT': {
      const event = action.event
      if (event.type !== 'session_init' && event.seq !== undefined && event.seq <= state.lastEventSeq) return state
      const next = handleServerEvent(state, event)
      return event.seq !== undefined ? { ...next, lastEventSeq: event.seq } : next
    }

    default:
      return state
  }
}
