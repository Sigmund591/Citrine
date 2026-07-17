from pathlib import Path
from src.kernel.prompt_builder import PromptBuilder

pb = PromptBuilder()
workspace = Path(".")
install = Path(".")
res_agent = pb.build_master_index_prompt(workspace, install, active_mode="agent", session_id="123")
res_chat = pb.build_master_index_prompt(workspace, install, active_mode="chat", session_id="123")
res_plan = pb.build_master_index_prompt(workspace, install, active_mode="plan", session_id="123")

print("--- AGENT ---")
print("success_criteria in agent:", "<success_criteria>" in res_agent)
print("failure_conditions in agent:", "<failure_conditions>" in res_agent)
print("scratchpad_notice in agent:", "live scratchpad at" in res_agent)
print("PLANNING in agent:", "PLANNING:" in res_agent)
print("CONVERSATIONAL in agent:", "CONVERSATIONAL:" in res_agent)

print("\n--- CHAT ---")
print("success_criteria in chat:", "Respond helpfully" in res_chat)
print("scratchpad_notice in chat:", "live scratchpad at" in res_chat)
print("CONVERSATIONAL in chat:", "CONVERSATIONAL:" in res_chat)

print("\n--- PLAN ---")
print("PLANNING in plan:", "PLANNING:" in res_plan)
print("scratchpad_notice in plan:", "live scratchpad at" in res_plan)
