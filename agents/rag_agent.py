"""
RAG (Retrieval-Augmented Generation) agent for unstructured trading desk documents.

Flow:
  1. At startup, chunk all markdown documents and embed them into ChromaDB
  2. On each query, embed the question and retrieve the top-k most similar chunks
  3. Pass the retrieved chunks to Claude to synthesize a grounded answer

Why RAG instead of just prompting Claude with all documents?
  The full document corpus is too large to fit in every prompt, and Claude
  doesn't need to read all 4 documents for every query. RAG lets us retrieve
  only the relevant sections — cheaper, faster, and more precise.

Why ChromaDB?
  It's fully local (no API calls for embeddings), easy to set up, and
  production-grade for retrieval use cases at this scale.
"""

import os
import re
import chromadb
from dotenv import load_dotenv

load_dotenv()
from chromadb.utils import embedding_functions
from langchain_anthropic import ChatAnthropic
from langchain_core.messages import HumanMessage, SystemMessage

DOCS_DIR = os.path.join(os.path.dirname(__file__), "..", "docs")
CHROMA_DIR = os.path.join(os.path.dirname(__file__), "..", "data", "chroma_db")

ANSWER_SYSTEM_PROMPT = """You are a senior risk analyst at a trading desk.

You will be given a user question and a set of relevant excerpts from internal
risk documents (daily risk reports, scenario analysis, risk policy, market commentary).

Your job: answer the question using ONLY the provided context. Be precise and professional.

Guidelines:
- Cite the source document name when you reference specific figures or policies.
- If a specific number is mentioned in the context, use it exactly.
- If the context doesn't contain enough information to answer, say so clearly.
- Do NOT make up information not present in the excerpts.
- Format dollar amounts with $ and commas. Format percentages clearly.
- Aim for 3–6 sentences unless the question requires a detailed breakdown.
"""


def chunk_document(text: str, doc_name: str, chunk_size: int = 400, overlap: int = 80) -> list[dict]:
    """
    Split a document into overlapping chunks for retrieval.

    Overlap ensures that context isn't lost at chunk boundaries — a sentence
    that straddles two chunks will appear in both, so retrieval won't miss it.
    """
    # Split on double newlines (paragraph boundaries) first for cleaner chunks
    paragraphs = re.split(r"\n\n+", text)
    chunks = []
    current_chunk = ""
    chunk_idx = 0

    for para in paragraphs:
        para = para.strip()
        if not para:
            continue

        if len(current_chunk) + len(para) < chunk_size:
            current_chunk += "\n\n" + para if current_chunk else para
        else:
            if current_chunk:
                chunks.append({
                    "text": current_chunk,
                    "doc": doc_name,
                    "chunk_id": f"{doc_name}_{chunk_idx}"
                })
                chunk_idx += 1
                # Overlap: keep the last paragraph from the previous chunk
                words = current_chunk.split()
                current_chunk = " ".join(words[-overlap:]) + "\n\n" + para
            else:
                current_chunk = para

    if current_chunk.strip():
        chunks.append({
            "text": current_chunk,
            "doc": doc_name,
            "chunk_id": f"{doc_name}_{chunk_idx}"
        })

    return chunks


class RAGAgent:
    def __init__(self, docs_dir: str = DOCS_DIR, chroma_dir: str = CHROMA_DIR):
        self.docs_dir = docs_dir
        self.llm = ChatAnthropic(
            model="claude-sonnet-4-6",
            max_tokens=1024,
        )
        self.collection = self._build_or_load_index(chroma_dir)

    def _build_or_load_index(self, chroma_dir: str):
        """
        Build the ChromaDB vector index from markdown documents.
        If the index already exists and documents haven't changed, reuse it.
        """
        client = chromadb.PersistentClient(path=chroma_dir)

        # ChromaDB's default embedding function uses a local ONNX MiniLM model
        # — no API key needed, completely free and fast.
        ef = embedding_functions.DefaultEmbeddingFunction()

        collection = client.get_or_create_collection(
            name="trading_desk_docs",
            embedding_function=ef,
            metadata={"hnsw:space": "cosine"},
        )

        # Re-index if collection is empty (first run or after clearing)
        if collection.count() == 0:
            print("Building RAG index from documents...")
            self._index_documents(collection)
            print(f"Indexed {collection.count()} chunks.")

        return collection

    def _index_documents(self, collection):
        """Read all markdown docs, chunk them, and add to ChromaDB."""
        doc_files = {
            "daily_risk_report.md": "Daily Risk Report",
            "scenario_analysis.md": "Scenario Analysis",
            "risk_policy.md": "Risk Policy",
            "market_commentary.md": "Market Commentary",
        }

        all_texts = []
        all_ids = []
        all_metadatas = []

        for filename, doc_name in doc_files.items():
            path = os.path.join(self.docs_dir, filename)
            if not os.path.exists(path):
                print(f"Warning: {path} not found, skipping.")
                continue

            with open(path, "r") as f:
                text = f.read()

            chunks = chunk_document(text, doc_name)
            for chunk in chunks:
                all_texts.append(chunk["text"])
                all_ids.append(chunk["chunk_id"])
                all_metadatas.append({"doc": chunk["doc"], "filename": filename})

        collection.add(
            documents=all_texts,
            ids=all_ids,
            metadatas=all_metadatas,
        )

    def _retrieve(self, question: str, top_k: int = 5) -> list[dict]:
        """Find the top-k most semantically similar chunks to the question."""
        results = self.collection.query(
            query_texts=[question],
            n_results=top_k,
        )

        chunks = []
        for i in range(len(results["documents"][0])):
            chunks.append({
                "text": results["documents"][0][i],
                "doc": results["metadatas"][0][i]["doc"],
                "distance": results["distances"][0][i],
            })
        return chunks

    def _generate_answer(self, question: str, chunks: list[dict]) -> str:
        # Build the context block from retrieved chunks
        context_parts = []
        for i, chunk in enumerate(chunks, 1):
            context_parts.append(f"[Source: {chunk['doc']}]\n{chunk['text']}")

        context = "\n\n---\n\n".join(context_parts)

        prompt = f"""User question: {question}

Relevant excerpts from internal documents:

{context}

Please answer the question based on the above context."""

        messages = [
            SystemMessage(content=ANSWER_SYSTEM_PROMPT),
            HumanMessage(content=prompt),
        ]
        response = self.llm.invoke(messages)
        return response.content.strip()

    def query(self, question: str, top_k: int = 5) -> dict:
        """
        Main entry point. Returns a dict with:
          answer  - plain-English response grounded in retrieved documents
          sources - list of {doc, text, distance} for the retrieved chunks
          agent   - 'rag' (for the router to track)
        """
        chunks = self._retrieve(question, top_k=top_k)
        answer = self._generate_answer(question, chunks)

        return {
            "answer": answer,
            "sources": [{"doc": c["doc"], "excerpt": c["text"][:300] + "...", "relevance": round(1 - c["distance"], 3)} for c in chunks],
            "agent": "rag",
        }

    def rebuild_index(self):
        """Force a full re-index of all documents (use after updating docs)."""
        client = chromadb.PersistentClient(path=CHROMA_DIR)
        client.delete_collection("trading_desk_docs")
        ef = embedding_functions.DefaultEmbeddingFunction()
        self.collection = client.create_collection(
            name="trading_desk_docs",
            embedding_function=ef,
            metadata={"hnsw:space": "cosine"},
        )
        self._index_documents(self.collection)
        print(f"Re-indexed {self.collection.count()} chunks.")
