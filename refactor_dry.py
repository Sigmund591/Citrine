import re
from pathlib import Path

def process_file(filepath):
    content = Path(filepath).read_text(encoding='utf-8')
    
    # Remove try/except ValueError for _resolve_path
    content = re.sub(
        r'(\s+)try:\s*\n\s+resolved = context\._resolve_path\(path\)\s*\n\s+except ValueError as e:\s*\n\s+return f"\[ERROR\] \{e\}"\s*\n',
        r'\1resolved = path\n',
        content
    )
    
    content = re.sub(
        r'(\s+)try:\s*\n\s+resolved = context\._resolve_path\(directory\)\s*\n\s+except ValueError as e:\s*\n\s+return f"\[ERROR\] \{e\}"\s*\n',
        r'\1resolved = directory\n',
        content
    )
    
    # For rename_file
    content = re.sub(
        r'(\s+)try:\s*\n\s+old_res = context\._resolve_path\(old_path\)\s*\n\s+new_res = context\._resolve_path\(new_path\)\s*\n',
        r'\1try:\n\1    old_res = old_path\n\1    new_res = new_path\n',
        content
    )
    
    # Change "identity.md" in path
    content = content.replace('"identity.md" in path', '"identity.md" in str(path)')
    content = content.replace('"identity.md" in directory', '"identity.md" in str(directory)')
    content = content.replace('"identity.md" in old_path or "identity.md" in new_path', '"identity.md" in str(old_path) or "identity.md" in str(new_path)')
    
    Path(filepath).write_text(content, encoding='utf-8')
    print(f"Refactored {filepath}")

for p in ["src/tools/builtin/file_ops.py", "src/tools/builtin/code_ops.py", "src/tools/builtin/search_ops.py", "src/tools/builtin/git_ops.py"]:
    process_file(p)
