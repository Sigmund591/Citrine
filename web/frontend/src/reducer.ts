// Citrine Web UI — State Reducer
// Processes server events into the Turn/Block model.
// Mirrors the message handler logic in src/ui/mixins/message_handlers_mixin.py

import type { SessionState, SessionAction, ServerEvent, Turn, Block } from './types'

export const initialState: SessionState = {
  sessionId: null,
  model: 'Citrine',
  turns: [],
  status: { state: 'Disconnected', tps: 0, ctxPct: 0 },
  toolBudget: { used: 0, total: 15 },
  connected: false,
  agentBusy: false,
  commands: [],
  activeMode: 'agent',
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
    case 'session_init':
      return {
        ...state,
        sessionId: event.session_id,
        model: event.model,
        commands: event.commands || state.commands,
        connected: true,
        status: { ...state.status, state: 'Idle' },
      }

    case 'clear_timeline':
      return {
        ...state,
        turns: [],
      }

    case 'toggle_sidebar':
      return state

    case 'turn_start':
      // The turn was already created in USER_MESSAGE; just mark agent as busy
      return { ...state, agentBusy: true }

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
      // Append to the last thinking or agent block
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

    case 'tool_start':
      return appendBlock(state, {
        kind: 'tool',
        toolCallId: event.tool_call_id,
        name: event.name,
        target: event.target,
        stdout: '',
        status: 'running',
      })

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
      return updateCurrentTurn(state, (turn) => {
        const blocks = turn.workGroup.blocks.map((b) =>
          b.kind === 'tool' && b.toolCallId === event.tool_call_id
            ? { ...b, status: event.status === 'success' ? 'success' as const : 'error' as const }
            : b,
        )
        return { ...turn, workGroup: { ...turn.workGroup, blocks } }
      })
    }

    case 'turn_response':
      return updateCurrentTurn(state, (turn) => {
        const trimmedResponse = event.content.trim()
        const blocks = turn.workGroup.blocks.filter((b) => {
          if (b.kind !== 'agent') return true
          const trimmedBlock = b.content.trim()
          if (trimmedBlock === trimmedResponse) return false
          // Strip raw tool call wrappers or final_answer JSON that may have streamed into an agent block
          if (trimmedBlock.includes('final_answer')) return false
          return true
        })
        return {
          ...turn,
          workGroup: { ...turn.workGroup, blocks, finalized: true },
          response: {
            content: event.content,
            title: event.title,
            nextSteps: event.next_steps || [],
          },
        }
      })

    case 'turn_complete':
      return { ...state, agentBusy: false }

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
      return { ...state, status: newStatus }
    }

    case 'tool_budget':
      return { ...state, toolBudget: { used: event.used, total: event.total } }

    case 'telemetry': {
      const tel = event.telemetry
      const newStatus = { ...state.status }
      if (typeof tel.tps === 'number') newStatus.tps = tel.tps
      return { ...state, status: newStatus }
    }

    case 'directory_tree':
      return appendBlock(state, {
        kind: 'directory_tree',
        path: event.path,
        content: event.content,
      })

    case 'error':
      return appendBlock(state, {
        kind: 'notice',
        text: event.text,
        level: 'error',
      })

    case 'set_turn':
      return state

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
        commands: action.commands || state.commands,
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
      const turnNumber = state.turns.length + 1
      const newTurn = createEmptyTurn(turnNumber, action.content)
      return {
        ...state,
        turns: [...state.turns, newTurn],
        agentBusy: true,
      }
    }

    case 'LOAD_SESSION':
      return {
        ...state,
        sessionId: action.sessionId,
        turns: action.turns,
        agentBusy: false,
      }

    case 'CLEAR_TIMELINE':
      return {
        ...state,
        turns: [],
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

    case 'SERVER_EVENT':
      return handleServerEvent(state, action.event)

    default:
      return state
  }
}
