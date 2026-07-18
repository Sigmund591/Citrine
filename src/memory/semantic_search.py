# Citrine v0.2.0
# src/memory/semantic_search.py
# Version: 1
# Purpose: Provides zero-dependency vector semantic search over the codebase.
#
# Owns:
#   - AST-based code chunking and markdown splitting.
#   - Generating vector embeddings via the Kernel.
#   - Executing similarity searches against the vector database.
#
# Does NOT own:
#   - SQLite connection internals (database.py).
#   - Automatically injecting context into ReAct turns (agent_loop.py).

import ast
import asyncio
import logging
from pathlib import Path
from typing import List, Dict, Any
from src.utils.file_utils import iter_workspace_files, safe_parse_ast
from src.memory.database import DatabaseManager
from src.utils import llm_utils

import litellm
from src.core import config as citrine_config

logger = logging.getLogger(__name__)


class SemanticSearchManager:
    """
    Provides vector semantic search over the codebase using sqlite-vec natively.
    Uses Ollama/LiteLLM for embeddings.
    """

    def __init__(self, workspace_root: Path, kernel_adapter=None):
        self.root = workspace_root

        # Initialize native SQLite database
        self.db = DatabaseManager(self.root)

        # Pull embedding model from config
        self.kernel = kernel_adapter
        if self.kernel:
            self.model = self.kernel.config.get(
                "model_embedding", "nomic-embed-text:latest"
            )
            self.base_url = self.kernel.config.get("base_url", "http://127.0.0.1:11434")
            self.backend = self.kernel.config.get("backend", "ollama")
        else:
            self.model = "nomic-embed-text:latest"
            self.base_url = "http://127.0.0.1:11434"
            self.backend = "ollama"

        # Correctly format the model name for LiteLLM if using Ollama
        if self.backend == "ollama" and not self.model.startswith("ollama/"):
            self.litellm_model = f"ollama/{self.model}"
        else:
            self.litellm_model = self.model

        # Semantic search tunables from config.yaml -> memory.semantic:
        sem_cfg = citrine_config.get("memory.semantic", {}) or {}
        self.max_indexed_files = int(sem_cfg.get("max_indexed_files", 500))
        self.embedding_batch_size = int(sem_cfg.get("embedding_batch_size", 50))
        self.default_top_k = int(sem_cfg.get("default_top_k", 5))
        ext_list = sem_cfg.get("indexed_extensions", [".py", ".md"])
        self.indexed_extensions = tuple(ext_list) if isinstance(ext_list, list) else (".py", ".md")
        self.result_display_max_chars = int(sem_cfg.get("result_display_max_chars", 1500))

    async def _get_embeddings(self, texts: List[str]) -> List[List[float]]:
        """Call LiteLLM to get vectors for a list of strings asynchronously."""
        if not texts:
            return []
        try:
            response = await litellm.aembedding(
                model=self.litellm_model, input=texts, api_base=self.base_url
            )
            return [d["embedding"] for d in response.data]
        except Exception as e:
            logger.error(
                f"Embeddings failed: {e}. If using Ollama, ensure you have pulled the model: `ollama pull {self.model}`"
            )
            return []

    async def _get_embedding(self, text: str) -> List[float]:
        """Call LiteLLM to get the vector for a string."""
        if not text.strip():
            return []
        res = await self._get_embeddings([text])
        return res[0] if res else []

    def _chunk_python_file(self, path: Path) -> List[Dict[str, Any]]:
        """Parses a Python file and returns semantic chunks (classes/functions)."""
        chunks = []
        try:
            tree = safe_parse_ast(path)
            if not tree:
                return []

            # Module docstring
            mod_doc = ast.get_docstring(tree) if isinstance(tree, ast.Module) else None
            if mod_doc:
                chunks.append(
                    {
                        "text": f"File {path.name} module description: {mod_doc}",
                        "line": 1,
                    }
                )

            for node in ast.walk(tree):
                if isinstance(node, ast.ClassDef):
                    cls_doc = ast.get_docstring(node) or "No docstring"
                    sig = f"class {node.name}"
                    chunks.append(
                        {
                            "text": f"{sig} in {path.name}: {cls_doc}",
                            "line": node.lineno,
                        }
                    )
                elif isinstance(node, ast.FunctionDef):
                    func_doc = ast.get_docstring(node) or "No docstring"
                    args = [a.arg for a in node.args.args]
                    sig = f"def {node.name}({', '.join(args)})"
                    chunks.append(
                        {
                            "text": f"{sig} in {path.name}: {func_doc}",
                            "line": node.lineno,
                        }
                    )
        except Exception:
            pass
        return chunks

    def _chunk_markdown_file(self, path: Path) -> List[Dict[str, Any]]:
        """Splits markdown into header-based chunks."""
        chunks = []
        try:
            content = path.read_text(encoding="utf-8", errors="replace")
            paragraphs = [
                p.strip() for p in content.split("\n\n") if len(p.strip()) > 50
            ]
            for i, p in enumerate(paragraphs):
                chunks.append({"text": f"From {path.name}:\n{p}", "line": 1})
        except Exception:
            pass
        return chunks

    def _chunk_generic_text_file(self, path: Path) -> List[Dict[str, Any]]:
        """Splits generic text files into overlapping line windows."""
        chunks = []
        try:
            content = path.read_text(encoding="utf-8", errors="replace")
            lines = content.splitlines()
            window_size = 50
            overlap = 10
            
            for i in range(0, len(lines), window_size - overlap):
                chunk_lines = lines[i:i+window_size]
                chunk_text = "\n".join(chunk_lines).strip()
                if len(chunk_text) > 20:
                    chunks.append({
                        "text": f"From {path.name} (Lines {i+1}-{i+len(chunk_lines)}):\n{chunk_text}",
                        "line": i+1
                    })
                    
                if i + window_size >= len(lines):
                    break
        except Exception:
            pass
        return chunks

    async def sync_index(self) -> str:
        """Scans the workspace, finds modified files, and updates their embeddings."""
        async with self.db.session() as conn:
            dirty = False
            extensions = self.indexed_extensions
            files_indexed = 0
            chunks_added = 0

            # Fetch current index state
            current_mtimes = {}
            async with conn.execute(
                "SELECT id, path, mtime FROM indexed_files"
            ) as cursor:
                async for row in cursor:
                    current_mtimes[row["path"]] = {"id": row["id"], "mtime": row["mtime"]}

            active_paths = set()
            MAX_FILES = self.max_indexed_files
            hit_limit = False

            for path in iter_workspace_files(self.root, extensions):
                if len(active_paths) >= MAX_FILES:
                    logger.warning(
                        f"Workspace too large. Stopping semantic index at {MAX_FILES} files."
                    )
                    hit_limit = True
                    break

                ext = path.suffix
                rel_path = str(path.relative_to(self.root))
                mtime_stat = await asyncio.to_thread(path.stat)
                mtime = mtime_stat.st_mtime
                if rel_path in active_paths:
                    continue
                active_paths.add(rel_path)

                # Check if up to date
                if (
                    rel_path in current_mtimes
                    and current_mtimes[rel_path]["mtime"] == mtime
                ):
                    continue

                # Needs update - delete existing first so cascade clears chunks
                if rel_path in current_mtimes:
                    await conn.execute(
                        "DELETE FROM indexed_files WHERE path = ?", (rel_path,)
                    )

                # Chunk file
                chunks = []
                if ext == ".py":
                    chunks = await asyncio.to_thread(self._chunk_python_file, path)
                elif ext == ".md":
                    chunks = await asyncio.to_thread(self._chunk_markdown_file, path)
                else:
                    chunks = await asyncio.to_thread(self._chunk_generic_text_file, path)

                valid_chunks = [c for c in chunks if c["text"].strip()]
                if not valid_chunks:
                    continue

                # Insert new file record (use REPLACE to prevent UNIQUE constraint failures during race conditions)
                cursor = await conn.execute(
                    "INSERT OR REPLACE INTO indexed_files (path, mtime) VALUES (?, ?)",
                    (rel_path, mtime),
                )
                file_id = cursor.lastrowid

                # Vectorize chunks
                texts_to_embed = [c["text"] for c in valid_chunks]
                all_embeddings = []
                batch_size = self.embedding_batch_size
                for i in range(0, len(texts_to_embed), batch_size):
                    batch_texts = texts_to_embed[i : i + batch_size]
                    batch_embeddings = await self._get_embeddings(batch_texts)
                    all_embeddings.extend(batch_embeddings)

                # Insert chunks into sqlite and virtual table
                for chunk, vec in zip(valid_chunks, all_embeddings):
                    if vec:
                        cursor = await conn.execute(
                            "INSERT INTO semantic_chunks (file_id, chunk_text, line_number) VALUES (?, ?, ?)",
                            (file_id, chunk["text"], chunk["line"]),
                        )
                        chunk_id = cursor.lastrowid

                        vec_bytes = self.db.serialize_vector(vec)
                        await conn.execute(
                            "INSERT INTO vec_chunks(rowid, chunk_embedding) VALUES (?, ?)",
                            (chunk_id, vec_bytes),
                        )

                await conn.commit()
                files_indexed += 1
                chunks_added += len(valid_chunks)
                dirty = True

            # Clean up deleted files from DB
            if hit_limit:
                deleted_paths = set()
            else:
                deleted_paths = set(current_mtimes.keys()) - active_paths

            for rel_path in deleted_paths:
                await conn.execute(
                    "DELETE FROM indexed_files WHERE path = ?", (rel_path,)
                )
                dirty = True

            if deleted_paths:
                await conn.commit()

            if dirty:
                msg = f"Successfully synced semantic index. Indexed {files_indexed} files and created {chunks_added} chunks."
                if hit_limit:
                    msg += f" (Capped at {MAX_FILES} files due to large workspace)"
                return msg
            return "Semantic index is already up to date."

    async def search(self, query: str, top_k: int | None = None) -> str:
        """Embeds the query and returns the top k closest chunks via sqlite-vec."""
        if top_k is None:
            top_k = self.default_top_k
        query_vec = await self._get_embedding(query)
        if not query_vec:
            return "Error: Failed to embed search query."

        vec_bytes = self.db.serialize_vector(query_vec)

        async with self.db.session() as conn:

            cursor = await conn.execute(
                """
                SELECT s.path, c.chunk_text, c.line_number, v.distance
                FROM vec_chunks v
                JOIN semantic_chunks c ON c.id = v.rowid
                JOIN indexed_files s ON s.id = c.file_id
                WHERE v.chunk_embedding MATCH ? AND k = ?
                ORDER BY v.distance
            """,
                (vec_bytes, top_k),
            )

            results = await cursor.fetchall()
            if not results:
                return (
                    "No semantic results found. Ensure your workspace has .py or .md files."
                )

            out = [f"=== SEMANTIC SEARCH RESULTS FOR: '{query}' ==="]
            for i, row in enumerate(results):
                path = row["path"]
                line = row["line_number"]
                text = row["chunk_text"]
                score = round(float(row["distance"]), 3)

                out.append(f"\n[{i + 1}] {path} (Line {line}) [Distance: {score}]")
                display_text = llm_utils.truncate_head(text, self.result_display_max_chars, suffix="...")
                out.append(f"  {display_text}")

            return "\n".join(out)
