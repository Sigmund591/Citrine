import sys
from pathlib import Path

project_root = Path(__file__).parent.parent.resolve()
sys.path.insert(0, str(project_root))
from src.utils.llm_utils import estimate_tokens

agents_content = (project_root / "AGENTS.md").read_text(encoding="utf-8")
injected_text = f'<system_file name="AGENTS.md">\n{agents_content}\n</system_file>\n\n'
tokens = estimate_tokens(injected_text)

print(f"The removal of AGENTS.md from the prompt saves exactly {tokens} tokens according to the Citrine tokenizer (len//4 heuristic).")
print(f"The exact string length of the injected AGENTS.md block is {len(injected_text)} characters.")
