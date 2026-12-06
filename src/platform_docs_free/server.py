#!/usr/bin/env python3
"""
Platform Docs MCP Server (FastEmbed) - Free semantic search across developer documentation.

This MCP server provides semantic search over documentation pages using
FastEmbed embeddings (BAAI/bge-small-en-v1.5) - completely free, no OpenAI API key needed!

Collection: platform-docs-fastembed
"""

import os
from typing import Optional

from dotenv import load_dotenv
from fastmcp import FastMCP
from langchain_community.embeddings import FastEmbedEmbeddings
from langchain_qdrant import QdrantVectorStore
from qdrant_client import QdrantClient

# Load environment variables
load_dotenv()

# Initialize MCP server
mcp = FastMCP("platform-docs-fastembed")

# Constants
COLLECTION_NAME = "platform-docs-fastembed"
DEFAULT_K = 5


def get_vector_store() -> QdrantVectorStore:
    """
    Initialize and return Qdrant vector store with FastEmbed embeddings.

    No OpenAI API key required - uses free local model.
    """
    qdrant_url = os.getenv("QDRANT_API_URL")
    qdrant_key = os.getenv("QDRANT_API_KEY")

    if not qdrant_url or not qdrant_key:
        raise ValueError(
            "QDRANT_API_URL and QDRANT_API_KEY must be set in environment variables"
        )

    # Initialize Qdrant client
    client = QdrantClient(
        url=qdrant_url,
        api_key=qdrant_key,
        prefer_grpc=True,
    )

    # Initialize FastEmbed embeddings (free, no API key needed)
    embeddings = FastEmbedEmbeddings(
        model_name="BAAI/bge-small-en-v1.5",
    )

    # Create vector store
    return QdrantVectorStore(
        client=client,
        collection_name=COLLECTION_NAME,
        embedding=embeddings,
    )


@mcp.tool()
def search_docs(query: str, k: int = DEFAULT_K, source: Optional[str] = None) -> str:
    """
    Search documentation using semantic similarity (FastEmbed - free).

    Use this tool to find relevant documentation pages based on natural language queries.
    Results are ranked by semantic similarity to your query.

    This server uses FastEmbed (BAAI/bge-small-en-v1.5) - no OpenAI API key needed!

    Args:
        query: Natural language search query (e.g., "How do I build a RAG agent?")
        k: Number of results to return (default: 5, max: 20)
        source: Optional filter by source name (e.g., "LangChain", "Anthropic", "Prefect")

    Returns:
        Formatted search results with titles, sources, URLs, and content previews
    """
    if not query.strip():
        return "Error during search: query must not be empty"

    k = max(1, min(k, 20))

    try:
        vector_store = get_vector_store()

        filter_dict = None
        if source:
            from qdrant_client.models import FieldCondition, Filter, MatchValue

            filter_dict = Filter(
                must=[
                    FieldCondition(
                        key="metadata.source_name", match=MatchValue(value=source)
                    )
                ]
            )

        try:
            results = vector_store.similarity_search(query, k=k, filter=filter_dict)
        except Exception as filter_error:
            if source and "Index required" in str(filter_error):
                results = vector_store.similarity_search(query, k=k * 3)
                results = [
                    doc for doc in results
                    if doc.metadata.get("source_name") == source
                ][:k]

                if not results:
                    return f"No results found for query '{query}' in source '{source}'."
            else:
                raise

        if not results:
            return f"No results found for query: '{query}'"

        output = [f"Found {len(results)} results for: '{query}' (FastEmbed)\n"]

        for i, doc in enumerate(results, 1):
            metadata = doc.metadata
            output.append(f"\n{'='*80}")
            output.append(f"Result {i}/{len(results)}")
            output.append(f"{'='*80}")
            output.append(f"Title: {metadata.get('title', 'Untitled')}")
            output.append(f"Source: {metadata.get('source_name', 'Unknown')}")
            output.append(f"URL: {metadata.get('source_url', 'N/A')}")
            output.append(f"Doc ID: {metadata.get('doc_id', 'N/A')}")

            if metadata.get('header_level') is not None:
                output.append(f"\n--- Hierarchy ---")
                output.append(f"Header Level: {metadata.get('header_level')}")
                output.append(f"Section Path: {metadata.get('section_path', 'N/A')}")
                if metadata.get('parent_title'):
                    output.append(f"Parent: {metadata.get('parent_title')}")

            output.append(f"\nContent Preview ({len(doc.page_content)} chars total):")
            output.append("-" * 80)

            preview_length = 1000
            if len(doc.page_content) > preview_length:
                output.append(doc.page_content[:preview_length] + "...")
                output.append(f"\n[Truncated. Full content: {len(doc.page_content)} chars]")
            else:
                output.append(doc.page_content)

        return "\n".join(output)

    except Exception as e:
        return f"Error during search: {str(e)}"


@mcp.tool()
def list_sources() -> str:
    """
    List all available documentation sources in the vector store.

    Use this tool to see which documentation sources are available for searching.

    Returns:
        List of available sources with document counts
    """
    try:
        vector_store = get_vector_store()
        client = vector_store.client

        source_counts = {}
        offset = None

        while True:
            result = client.scroll(
                collection_name=COLLECTION_NAME,
                limit=100,
                offset=offset,
                with_payload=['metadata.source_name'],
                with_vectors=False,
            )

            points, next_offset = result

            for point in points:
                source = point.payload.get('metadata', {}).get('source_name', 'Unknown')
                source_counts[source] = source_counts.get(source, 0) + 1

            if next_offset is None:
                break
            offset = next_offset

        output = ["Available Documentation Sources (FastEmbed collection):\n"]
        output.append(f"{'Source':<15} {'Documents':<10}")
        output.append("-" * 30)

        for source, count in sorted(source_counts.items()):
            output.append(f"{source:<15} {count:<10}")

        output.append("-" * 30)
        output.append(f"{'TOTAL':<15} {sum(source_counts.values()):<10}")

        output.append(
            "\n\nUse the 'source' parameter in search_docs() to filter by a specific source."
        )
        output.append("Example: search_docs('authentication', source='Anthropic')")
        output.append("\nNote: This collection uses FastEmbed (free, no API key)")

        return "\n".join(output)

    except Exception as e:
        return f"Error retrieving source counts: {str(e)}"


if __name__ == "__main__":
    mcp.run()
