import shutil
from pathlib import Path

def main():
    root = Path(__file__).parent.resolve()
    
    # Define all memory, telemetry, and legacy artifact directories
    directories_to_remove = [
        root / ".citrine",
        root / "output",
        root / "turns",
        root / "memory"
    ]
    
    print("🧹 Citrine Memory Wiping Utility")
    print("=" * 40)
    
    wiped_any = False
    for dir_path in directories_to_remove:
        if dir_path.exists() and dir_path.is_dir():
            try:
                shutil.rmtree(dir_path)
                print(f"[SUCCESS] Deleted: {dir_path.relative_to(root)}/")
                wiped_any = True
            except Exception as e:
                print(f"[ERROR] Failed to delete {dir_path.relative_to(root)}/: {e}")
        else:
            print(f"[SKIPPED] Directory not found: {dir_path.name}/")
            
    print("=" * 40)
    if wiped_any:
        print("Memory wiped completely. Ready for a fresh start.")
    else:
        print("Workspace is already clean.")

if __name__ == "__main__":
    main()
