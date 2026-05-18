# Citrine v0.0.2
# src/memory/semantic_search.py
# Version: 1
# Purpose: Provides zero-dependency vector semantic search over the codebase.

import ast
import json
import logging
from pathlib import Path
from typing import List, Dict, Any
import numpy as np
from src.core.file_utils import iter_workspace_files, safe_parse_ast

# We'll use litellm for embedding
import litellm
import os

logger = logging.getLogger(__name__)

class SemanticSearchManager:
    """
    Provides zero-dependency vector semantic search over the codebase.
    Uses Ollama/LiteLLM for embeddings and numpy for cosine similarity.
    """
    def __init__(self, workspace_root: Path, kernel_adapter=None):
        self.root = workspace_root
        self.memory_dir = self.root / ".citrine" / "memory"
        self.cache_file = self.memory_dir / "vector_cache.json"
        
        # Pull embedding model from config
        self.kernel = kernel_adapter
        if self.kernel:
            self.model = self.kernel.config.get("model_embedding", "nomic-embed-text:latest")
            self.base_url = self.kernel.config.get("base_url", "http://127.0.0.2:11434")
            self.backend = self.kernel.config.get("backend", "ollama")
        else:
            self.model = "nomic-embed-text:latest"
            self.base_url = "http://127.0.0.2:11434"
            self.backend = "ollama"

        # Correctly format the model name for LiteLLM if using Ollama
        if self.backend == "ollama" and not self.model.startswith("ollama/"):
            self.litellm_model = f"ollama/{self.model}"
        else:
            self.litellm_model = self.model

        # The cache structure: { path_hash: { "timestamp": float, "chunks": [{"text": str, "vector": list[float], "line": int}] } }
        self.cache: Dict[str, Any] = self._load_cache()
        self._build_in_memory_index()

    def _build_in_memory_index(self):
        self._in_memory_chunks = []
        for rel_path, file_data in self.cache.items():
            for chunk in file_data.get("chunks", []):
                vec = chunk.get("vector")
                if vec:
                    vec_np = np.array(vec)
                    norm = np.linalg.norm(vec_np)
                    if norm > 0:
                        vec_np = vec_np / norm
                    self._in_memory_chunks.append({
                        "path": rel_path,
                        "line": chunk["line"],
                        "text": chunk["text"],
                        "vector": vec_np
                    })

    def _load_cache(self) -> Dict[str, Any]:
        if self.cache_file.exists():
            try:
                with open(self.cache_file, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception as e:
                logger.error(f"Failed to load vector cache: {e}")
        return {}

    def _save_cache(self):
        self.memory_dir.mkdir(parents=True, exist_ok=True)
        try:
            with open(self.cache_file, "w", encoding="utf-8") as f:
                json.dump(self.cache, f)
        except Exception as e:
            logger.error(f"Failed to save vector cache: {e}")

    def _get_embeddings(self, texts: List[str]) -> List[List[float]]:
        """Call LiteLLM to get vectors for a list of strings."""
        if not texts:
            return []
        try:
            response = litellm.embedding(
                model=self.litellm_model,
                input=texts,
                api_base=self.base_url
            )
            return [d["embedding"] for d in response.data]
        except Exception as e:
            logger.error(f"Embeddings failed: {e}")
            return []

    def _get_embedding(self, text: str) -> List[float]:
        """Call LiteLLM to get the vector for a string."""
        if not text.strip():
            return []
        res = self._get_embeddings([text])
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
                chunks.append({
                    "text": f"File {path.name} module description: {mod_doc}",
                    "line": 1
                })

            for node in ast.walk(tree):
                if isinstance(node, ast.ClassDef):
                    cls_doc = ast.get_docstring(node) or "No docstring"
                    sig = f"class {node.name}"
                    chunks.append({
                        "text": f"{sig} in {path.name}: {cls_doc}",
                        "line": node.lineno
                    })
                elif isinstance(node, ast.FunctionDef):
                    func_doc = ast.get_docstring(node) or "No docstring"
                    args = [a.arg for a in node.args.args]
                    sig = f"def {node.name}({', '.join(args)})"
                    chunks.append({
                        "text": f"{sig} in {path.name}: {func_doc}",
                        "line": node.lineno
                    })
        except Exception:
            pass
        return chunks

    def _chunk_markdown_file(self, path: Path) -> List[Dict[str, Any]]:
        """Splits markdown into header-based chunks."""
        chunks = []
        try:
            content = path.read_text(encoding="utf-8", errors="replace")
            # Very simple chunking: split by paragraphs, group into larger blocks if needed.
            # For simplicity, split by double newline and keep chunks > 50 chars.
            paragraphs = [p.strip() for p in content.split("\n\n") if len(p.strip()) > 50]
            # Since we don't have accurate line numbers for this simple split, we default to 1.
            # A more robust parser could track lines.
            for i, p in enumerate(paragraphs):
                chunks.append({
                    "text": f"From {path.name}:\n{p}",
                    "line": 1
                })
        except Exception:
            pass
        return chunks

    def sync_index(self) -> str:
        """Scans the workspace, finds modified files, and updates their embeddings."""
        dirty = False
        extensions = (".py", ".md")
        files_indexed = 0
        chunks_added = 0
        
        for path in iter_workspace_files(self.root, extensions):
            ext = path.suffix
            rel_path = str(path.relative_to(self.root))
            mtime = path.stat().st_mtime
                
            # Check cache
            if rel_path in self.cache and self.cache[rel_path].get("timestamp") == mtime:
                continue # Up to date
            
            # Needs update
            chunks = []
            if ext == ".py":
                chunks = self._chunk_python_file(path)
            elif ext == ".md":
                chunks = self._chunk_markdown_file(path)
                
            # Vectorize chunks
            vectorized_chunks = []
            valid_chunks = [c for c in chunks if c["text"].strip()]
            texts_to_embed = [c["text"] for c in valid_chunks]
            
            batch_size = 50
            all_embeddings = []
            for i in range(0, len(texts_to_embed), batch_size):
                batch_texts = texts_to_embed[i:i+batch_size]
                batch_embeddings = self._get_embeddings(batch_texts)
                all_embeddings.extend(batch_embeddings)
                
            # LiteLLM should return same number of embeddings as texts, but let's be safe
            for chunk, vec in zip(valid_chunks, all_embeddings):
                if vec:
                    vectorized_chunks.append({
                        "text": chunk["text"],
                        "line": chunk["line"],
                        "vector": vec
                    })
            
            self.cache[rel_path] = {
                "timestamp": mtime,
                "chunks": vectorized_chunks
            }
            files_indexed += 1
            chunks_added += len(vectorized_chunks)
            dirty = True
            
        if dirty:
            self._save_cache()
            self._build_in_memory_index()
            return f"Successfully synced semantic index. Indexed {files_indexed} files and created {chunks_added} chunks."
        return "Semantic index is already up to date."
    def search(self, query: str, top_k: int = 5) -> str:
        """Embeds the query and returns the top k closest chunks across the workspace."""
        query_vec = self._get_embedding(query)
        if not query_vec:
            return "Error: Failed to embed search query."
            
        q_np = np.array(query_vec)
        q_norm = np.linalg.norm(q_np)
        if q_norm > 0:
            q_np = q_np / q_norm
        
        import heapq
        results = []
        for chunk in self._in_memory_chunks:
            c_np = chunk["vector"]
            sim = np.dot(q_np, c_np)
            results.append((sim, chunk["path"], chunk["line"], chunk["text"]))
                
        if not results:
            return "No semantic results found. Ensure your workspace has .py or .md files."
            
        # Use heapq.nlargest for top_k
        top_results = heapq.nlargest(top_k, results, key=lambda x: x[0])
        
        out = [f"=== SEMANTIC SEARCH RESULTS FOR: '{query}' ==="]
        for i, (sim, path, line, text) in enumerate(top_results):
            score = round(float(sim), 3)
            out.append(f"\n[{i+1}] {path} (Line {line}) [Sim: {score}]")
            # Truncate text if it's extremely long, but allow enough context
            display_text = text if len(text) < 1500 else text[:1500] + "..."
            out.append(f"  {display_text}")
            
        return "\n".join(out)
