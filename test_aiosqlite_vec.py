import asyncio
import aiosqlite
import sqlite_vec

async def main():
    async with aiosqlite.connect(":memory:") as conn:
        await conn.enable_load_extension(True)
        # Check what sqlite_vec exposes
        print(dir(sqlite_vec))
        # Usually it exposes loadable_path()
        if hasattr(sqlite_vec, "loadable_path"):
            await conn.execute(f"SELECT load_extension('{sqlite_vec.loadable_path()}')")
        else:
            print("No loadable_path found")
        await conn.enable_load_extension(False)
        print("Loaded successfully")

asyncio.run(main())
