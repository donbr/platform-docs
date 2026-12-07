# Source and embedding scope

Generated declarations; no runtime data or collection contents are inspected.

## Download and extraction declarations

| Module | Declaration | Sources |
|---|---|---|
| [scripts/download_llms_raw.py](../../../scripts/download_llms_raw.py) | SOURCES | Anthropic, ConfidentAI, Cursor, DeepEval, FastMCP, GoogleADK, Grok, Kestra, LangChain, McpProtocol, OpenAI, Prefect, PydanticAI, Supabase, Temporal, Vue |
| [scripts/fetch_sitemap_pages.py](../../../scripts/fetch_sitemap_pages.py) | SITEMAP_SOURCES | {'Zep': {'sitemap': 'https://help.getzep.com/sitemap.xml', 'exclude_segments': {'v2', 'v3', 'changelog'}, 'min_pages': 265}} (unresolved) |
| [scripts/split_llms_pages.py](../../../scripts/split_llms_pages.py) | SOURCES_WITH_URL | Anthropic, ConfidentAI, FastMCP, Kestra, LangChain, McpProtocol, Prefect |
| [scripts/split_llms_pages.py](../../../scripts/split_llms_pages.py) | SOURCES_HEADER_ONLY | GoogleADK, OpenAI, PydanticAI, Supabase, Vue |
| [scripts/split_llms_pages.py](../../../scripts/split_llms_pages.py) | SOURCES_MULTI_LEVEL | Temporal |
| [scripts/split_llms_pages.py](../../../scripts/split_llms_pages.py) | SOURCES_GROK | Grok |
| [scripts/split_llms_pages.py](../../../scripts/split_llms_pages.py) | SOURCES_INLINE_PATH | DeepEval |

## Declaration differences

- Downloaded sources without an extraction strategy: Cursor.

Differences describe source declarations, not proof of pipeline failure.

## Uploader and server inputs

| Module | Page input | Collection default | Embedding CLI choices | Module dimension constant |
|---|---|---|---|---|
| [scripts/upload_to_qdrant.py](../../../scripts/upload_to_qdrant.py) | DATA_DIR / 'interim' / 'pages' (unresolved) | COLLECTION_NAME (= "platform-docs") | not declared | 1536 |
| [scripts/upload_to_qdrant_fastembed.py](../../../scripts/upload_to_qdrant_fastembed.py) | DATA_DIR / 'interim' / 'pages' (unresolved) | COLLECTION_NAME (= "platform-docs-fastembed") | not declared | 384 |
| [src/platform_docs/server.py](../../../src/platform_docs/server.py) | not declared | "platform-docs" | not declared | not declared |
| [src/platform_docs_free/server.py](../../../src/platform_docs_free/server.py) | not declared | "platform-docs-fastembed" | not declared | not declared |

## Embedding constructor declarations

| Module / symbol | Constructor | Model | Dimensions argument | Module dimension constant |
|---|---|---|---|---|
| [scripts/embedding_config.py](../../../scripts/embedding_config.py) / get_embeddings | langchain_openai.OpenAIEmbeddings | "text-embedding-3-small" | 1536 | not declared |
| [scripts/upload_to_qdrant_fastembed.py](../../../scripts/upload_to_qdrant_fastembed.py) / get_fastembed_embeddings | langchain_community.embeddings.FastEmbedEmbeddings | "BAAI/bge-small-en-v1.5" | not declared | 384 |
| [src/platform_docs/server.py](../../../src/platform_docs/server.py) / get_vector_store | langchain_openai.OpenAIEmbeddings | "text-embedding-3-small" | 1536 | not declared |
| [src/platform_docs_free/server.py](../../../src/platform_docs_free/server.py) / get_vector_store | langchain_community.embeddings.FastEmbedEmbeddings | "BAAI/bge-small-en-v1.5" | not declared | not declared |

Constructor defaults and model dimensions are not inferred from library knowledge.
Module constants are separate evidence and are not assumed to govern every constructor.
