import yaml
content = """---
name: os_prompts_config.yaml
purpose: test
---
success_criteria: |
  hello
"""
try:
    print(yaml.safe_load(content))
except Exception as e:
    print(f"Error: {e}")
