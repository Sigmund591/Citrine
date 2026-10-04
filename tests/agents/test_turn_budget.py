# Citrine
# tests/agents/test_turn_budget.py
# Purpose: Unit tests for TurnBudget state transitions and exhaustion predicates.

from src.agents.turn_budget import TurnBudget


def test_turn_budget_initial_state():
    budget = TurnBudget(soft_limit=10, hard_limit=20, max_iterations=15)
    assert budget.soft_limit == 10
    assert budget.hard_limit == 20
    assert budget.max_iterations == 15
    assert budget.tools_used == 0
    assert budget.stranded_count == 0
    assert not budget.soft_exhausted
    assert not budget.hard_exhausted
    assert not budget.is_exhausted(0)


def test_turn_budget_usage_and_exhaustion():
    budget = TurnBudget(soft_limit=2, hard_limit=4, max_iterations=5)

    assert budget.use_tool() == 1
    assert not budget.soft_exhausted

    assert budget.use_tool() == 2
    assert budget.soft_exhausted
    assert not budget.hard_exhausted

    budget.use_tool()
    assert budget.tools_used == 3
    assert not budget.hard_exhausted

    budget.use_tool()
    assert budget.tools_used == 4
    assert budget.hard_exhausted
    assert budget.is_exhausted(0)


def test_turn_budget_iteration_exhaustion():
    budget = TurnBudget(soft_limit=10, hard_limit=20, max_iterations=5)
    assert not budget.is_exhausted(3)
    assert budget.is_exhausted(4)  # max_iterations - 1


def test_turn_budget_force_exhaust():
    budget = TurnBudget(soft_limit=5, hard_limit=10)
    budget.force_exhaust()
    assert budget.tools_used == 10
    assert budget.hard_exhausted


def test_turn_budget_stranding_progression():
    budget = TurnBudget()
    assert not budget.record_strand_and_check_terminal()  # 1
    assert not budget.record_strand_and_check_terminal()  # 2
    assert not budget.record_strand_and_check_terminal()  # 3
    assert budget.record_strand_and_check_terminal()  # 4 (> 3 -> True)
    assert budget.stranded_count == 4


def test_turn_budget_reset_strand():
    budget = TurnBudget()
    budget.record_strand_and_check_terminal()
    budget.record_strand_and_check_terminal()
    assert budget.stranded_count == 2
    budget.reset_strand()
    assert budget.stranded_count == 0
